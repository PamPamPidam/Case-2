"""Кейс 2. Маршруты заявок на закупку (ЭЛМА).

Только стандартная библиотека Python. Строит варианты маршрутов по
завершённым действиям, считает переходы между этапами, возвраты,
длительности, роли и проверяет связь суммы заявки с допсогласованием.

Пишет:
- data/variants.csv               (Variant, Route, NumberOfCases, Share)
- data/student_transitions.csv    (SourceActivity, TargetActivity)
- data/transitions_frequency.csv  (SourceActivity, TargetActivity, Frequency)
- data/process_stats.csv          (активности, роли, длительности, возвраты, порог)

Запуск:
    python case2_elma.py --input ..\\data\\students.csv --out ..\\data
"""

import argparse
import csv
import os
import statistics
from collections import Counter, defaultdict
from datetime import datetime

START_TYPE = "process_started"
COMPLETED_TYPES = {"task_completed", "automatic_completed", "process_completed"}
TOP_TRANSITIONS = 12
THRESHOLD = 150000

ALIASES = {
    "case": ["processinstanceid", "caseid", "processid", "instanceid"],
    "event_index": ["eventindex", "event_index", "index", "step"],
    "activity": ["activityname", "activity", "activityname_ru", "этап", "активность"],
    "event_type": ["eventtype", "event_type", "type"],
    "role": ["role", "роль"],
    "timestamp": ["timestamp", "time", "datetime"],
    "amount": ["amount", "sum", "сумма"],
    "result": ["result", "результат"],
    "user": ["userid", "user", "resource"],
}


def detect_delimiter(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        line = f.readline()
    return ";" if line.count(";") > line.count(",") else ","


def map_columns(fieldnames):
    normalized = {name.strip().lower(): name for name in fieldnames if name}
    mapping = {}
    for key, options in ALIASES.items():
        for option in options:
            for low, original in normalized.items():
                if low == option:
                    mapping[key] = original
                    break
            if key in mapping:
                break
    return mapping


def parse_ts(value):
    if not value:
        return None
    text = value.strip()
    if len(text) > 19 and text[19] in "+-":
        text = text[:19]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", default=os.path.join("..", "data"))
    args = ap.parse_args()

    if not os.path.exists(args.input):
        raise SystemExit(f"Файл не найден: {args.input}")

    delimiter = detect_delimiter(args.input)
    with open(args.input, encoding="utf-8-sig", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        columns = map_columns(reader.fieldnames or [])
        missing = [k for k in ("case", "activity", "event_type") if k not in columns]
        if missing:
            raise SystemExit("Нет обязательных колонок: " + ", ".join(missing) +
                             "\nНайдено: " + ", ".join(reader.fieldnames or []))
        rows = []
        for row in reader:
            case = (row.get(columns["case"]) or "").strip()
            activity = (row.get(columns["activity"]) or "").strip()
            if not case or not activity:
                continue
            try:
                index = int(float(str(row.get(columns.get("event_index"), "0")).replace(",", ".")))
            except ValueError:
                index = 0
            rows.append({
                "case": case,
                "activity": activity,
                "type": (row.get(columns["event_type"]) or "").strip().lower(),
                "role": (row.get(columns.get("role"), "") or "").strip(),
                "ts": parse_ts(row.get(columns.get("timestamp"), "")),
                "index": index,
                "amount": row.get(columns.get("amount"), "") or "",
                "result": (row.get(columns.get("result"), "") or "").strip(),
            })

    cases = defaultdict(list)
    for row in rows:
        cases[row["case"]].append(row)
    for events in cases.values():
        events.sort(key=lambda e: (e["index"], e["ts"] or datetime.min))

    routes = {}
    for case_id, events in cases.items():
        route = [e["activity"] for e in events
                 if e["type"] == START_TYPE or e["type"] in COMPLETED_TYPES]
        routes[case_id] = route

    total_cases = len(routes)
    route_counts = Counter(tuple(route) for route in routes.values() if route)
    top = route_counts.most_common(8)

    variant_rows = []
    used = 0
    for index, (route, count) in enumerate(top, start=1):
        used += count
        variant_rows.append([f"Вариант {index}", " > ".join(route), count,
                             round(count / total_cases, 3)])
    rest = total_cases - used
    if rest > 0:
        variant_rows.append(["Прочие", "остальные маршруты", rest, round(rest / total_cases, 3)])
    share_sum = sum(row[3] for row in variant_rows)
    if variant_rows:
        variant_rows[0][3] = round(variant_rows[0][3] + (1.0 - share_sum), 3)

    transitions = Counter()
    for route in routes.values():
        for source, target in zip(route, route[1:]):
            transitions[(source, target)] += 1
    top_transitions = transitions.most_common(TOP_TRANSITIONS)

    activity_counts = Counter(e["activity"] for e in rows if e["type"] in COMPLETED_TYPES)
    roles_by_activity = defaultdict(Counter)
    for event in rows:
        if event["type"] in COMPLETED_TYPES:
            roles_by_activity[event["activity"]][event["role"]] += 1

    durations = defaultdict(list)
    for events in cases.values():
        for previous, current in zip(events, events[1:]):
            if previous["ts"] and current["ts"]:
                delta = (current["ts"] - previous["ts"]).total_seconds() / 3600.0
                if delta >= 0:
                    durations[current["activity"]].append(delta)

    returns = Counter()
    endings = Counter()
    above = below = above_extra = below_extra = 0
    for case_id, events in cases.items():
        reworks = sum(1 for e in events if e["activity"] == "Доработка заявки")
        returns[reworks] += 1
        last = events[-1]["activity"]
        if events[-1]["type"] == "process_completed":
            endings[last] += 1
        try:
            amount = float(str(events[0]["amount"]).replace(",", ".").replace(" ", ""))
        except ValueError:
            amount = 0.0
        extra = any(e["activity"] == "Дополнительное согласование" for e in events)
        if amount >= THRESHOLD:
            above += 1
            above_extra += extra
        else:
            below += 1
            below_extra += extra

    stats = []
    for activity, count in activity_counts.most_common():
        roles = roles_by_activity[activity]
        main_role, main_count = roles.most_common(1)[0]
        stats.append(["activity", activity, count, f"{main_role} {main_count}"])
    for activity, values in sorted(durations.items(), key=lambda x: -len(x[1])):
        stats.append(["duration_hours", activity, round(statistics.median(values), 2), len(values)])
    for count, cases_count in sorted(returns.items()):
        stats.append(["returns", f"{count} возвратов", cases_count, ""])
    for name, count in endings.most_common():
        stats.append(["ending", name, count, round(count * 100.0 / total_cases, 1)])
    stats.append(["threshold", "заявок от 150 000", above, ""])
    stats.append(["threshold", "из них с допсогласованием", above_extra,
                  round(above_extra * 100.0 / above, 1) if above else 0.0])
    stats.append(["threshold", "заявок до 150 000", below, ""])
    stats.append(["threshold", "из них с допсогласованием", below_extra,
                  round(below_extra * 100.0 / below, 1) if below else 0.0])

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "variants.csv"), "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["Variant", "Route", "NumberOfCases", "Share"])
        writer.writerows(variant_rows)

    with open(os.path.join(args.out, "student_transitions.csv"), "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["SourceActivity", "TargetActivity"])
        for (source, target), _ in top_transitions:
            writer.writerow([source, target])

    with open(os.path.join(args.out, "transitions_frequency.csv"), "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["SourceActivity", "TargetActivity", "Frequency"])
        for (source, target), count in top_transitions:
            writer.writerow([source, target, count])

    with open(os.path.join(args.out, "process_stats.csv"), "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["section", "metric", "value", "extra"])
        writer.writerows(stats)

    print(f"событий={len(rows)} экземпляров={total_cases} маршрутов={len(route_counts)}")
    print(f"вариантов={len(variant_rows)} сумма долей={sum(r[3] for r in variant_rows):.3f} "
          f"сумма экземпляров={sum(r[2] for r in variant_rows)}")
    print(f"переходов всего={len(transitions)} в отчёте={len(top_transitions)}")
    print("записаны variants.csv, student_transitions.csv, transitions_frequency.csv, process_stats.csv")


if __name__ == "__main__":
    main()
