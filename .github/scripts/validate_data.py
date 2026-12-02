#!/usr/bin/env python3
"""校验 SekaiRanking-Archive 数据仓库。

检查内容：
- archive/{region}/{event_id}/ 下四个文件齐全、大小合理
- history.csv.gz 可解压、表头正确、行数/sha256 与 meta.json 一致
- final.json 的档位分数随排名递减
- meta/events.json 索引覆盖所有归档活动
- latest 分支（如果存在）三份预测快照可解析

有 ERROR 时退出码非 0，GitHub Actions 会标红并通知仓库所有者。
"""
import glob
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys

ERRORS: list[str] = []
WARNINGS: list[str] = []
MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_HISTORY_ROWS = 500_000
HISTORY_HEADER = "event_id,to_end_hour,from_start_hour,score,rank,timestamp"
REQUIRED_FILES = ("history.csv.gz", "final.json", "eval.json", "meta.json")
REGIONS = ("jp", "tw", "cn")


def error(message: str) -> None:
    ERRORS.append(message)
    print(f"::error::{message}")


def warning(message: str) -> None:
    WARNINGS.append(message)
    print(f"::warning::{message}")


def load_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        error(f"{path} 不是合法 JSON: {e}")
        return None


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_history(event_path: str, meta: dict | None):
    """返回 (行数, 出现过的档位集合)。"""
    path = os.path.join(event_path, "history.csv.gz")
    rows = 0
    ranks: set[int] = set()
    first_event_id = None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        header = f.readline().strip()
        if header != HISTORY_HEADER:
            error(f"{path} 表头错误: {header!r}")
            return 0, ranks
        for line in f:
            if not line.strip():
                continue
            rows += 1
            if rows > MAX_HISTORY_ROWS:
                error(f"{path} 行数超过 {MAX_HISTORY_ROWS}")
                break
            parts = line.rstrip("\n").split(",")
            if len(parts) != 6:
                error(f"{path} 第 {rows + 1} 行列数错误")
                break
            if rows == 1:
                first_event_id = int(parts[0])
            ranks.add(int(parts[4]))
            if int(parts[3]) <= 0:
                error(f"{path} 第 {rows + 1} 行 score <= 0")
                break
    if meta is not None:
        if rows != meta.get("rows"):
            error(f"{path} 行数 {rows} 与 meta.json 记录的 {meta.get('rows')} 不一致")
        expected_sha = meta.get("history_sha256")
        if expected_sha and sha256_file(path) != expected_sha:
            error(f"{path} sha256 与 meta.json 不一致")
        if first_event_id is not None and str(first_event_id) != str(meta.get("event_id")):
            error(f"{path} 中的 event_id 与 meta.json 不一致")
        if sorted(ranks) != sorted(meta.get("ranks") or []):
            error(f"{path} 中的档位与 meta.json 不一致")
    return rows, ranks


def validate_final(path: str):
    data = load_json(path)
    if data is None:
        return
    scores = data.get("final_scores")
    if not isinstance(scores, dict) or not scores:
        error(f"{path} 缺少 final_scores")
        return
    items = []
    for key, value in scores.items():
        try:
            items.append((int(key), int(value)))
        except (TypeError, ValueError):
            error(f"{path} 档位 {key!r} 的分数不是整数")
            return
    items.sort()
    for (rank_a, score_a), (rank_b, score_b) in zip(items, items[1:]):
        if score_b > score_a:
            warning(f"{path} 分数未严格随排名递减: rank {rank_a}={score_a}, rank {rank_b}={score_b}")
            break


def validate_eval(path: str):
    data = load_json(path)
    if data is None or not data.get("available"):
        return
    errors = data.get("errors")
    if not isinstance(errors, dict) or not errors:
        error(f"{path} available=true 但 errors 为空")
        return
    for key, item in errors.items():
        if not all(k in item for k in ("predicted", "actual", "abs_error", "rel_error")):
            error(f"{path} 档位 {key} 的误差字段不完整")
            break


def validate_archive() -> int:
    count = 0
    for region in REGIONS:
        for event_path in sorted(glob.glob(os.path.join("archive", region, "*"))):
            if not os.path.isdir(event_path):
                continue
            count += 1
            event_name = os.path.basename(event_path)
            if not re.fullmatch(r"\d{4,}", event_name):
                error(f"{event_path} 目录名应为补零的 event_id")
            for filename in REQUIRED_FILES:
                path = os.path.join(event_path, filename)
                if not os.path.exists(path):
                    error(f"{path} 缺失")
                    continue
                size = os.path.getsize(path)
                if size == 0:
                    error(f"{path} 为空文件")
                elif size > MAX_FILE_SIZE:
                    error(f"{path} 大小 {size} 超过 {MAX_FILE_SIZE}")
            meta = load_json(os.path.join(event_path, "meta.json"))
            if os.path.exists(os.path.join(event_path, "history.csv.gz")) and meta is not None:
                try:
                    validate_history(event_path, meta)
                except Exception as e:  # noqa: BLE001
                    error(f"{event_path}/history.csv.gz 解压失败: {e}")
            validate_final(os.path.join(event_path, "final.json"))
            validate_eval(os.path.join(event_path, "eval.json"))
    return count


def validate_index(archive_count: int):
    path = "meta/events.json"
    data = load_json(path)
    if data is None:
        return
    events = data.get("events")
    if not isinstance(events, list):
        error(f"{path} 缺少 events 列表")
        return
    if len(events) != archive_count:
        error(f"{path} 索引 {len(events)} 期，但 archive 目录有 {archive_count} 期")
    seen = set()
    for event in events:
        key = (event.get("region"), event.get("event_id"))
        if key in seen:
            error(f"{path} 存在重复活动 {key}")
        seen.add(key)
        event_path = event.get("path")
        if not event_path or not os.path.isdir(event_path):
            error(f"{path} 中的路径不存在: {event_path!r}")
    for region in REGIONS:
        for event_path in glob.glob(os.path.join("archive", region, "*")):
            if not os.path.isdir(event_path):
                continue
            key = (region, int(os.path.basename(event_path)))
            if key not in seen:
                error(f"{path} 缺少活动 {key} 的索引记录")


def validate_latest():
    fetched = subprocess.run(
        ["git", "fetch", "--depth=1", "--no-tags", "origin",
         "+refs/heads/latest:refs/remotes/origin/latest"],
        capture_output=True, text=True,
    )
    if fetched.returncode != 0:
        warning("latest 分支不存在或无法获取，跳过实时预测校验")
        return
    for region in REGIONS:
        result = subprocess.run(
            ["git", "show", f"origin/latest:latest/{region}.json"],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            warning(f"latest/{region}.json 不存在")
            continue
        try:
            data = json.loads(result.stdout)
        except Exception as e:  # noqa: BLE001
            error(f"latest/{region}.json 不是合法 JSON: {e}")
            continue
        rank_data = data.get("rank_data")
        if not isinstance(rank_data, dict) or not rank_data:
            error(f"latest/{region}.json 缺少 rank_data")
        if not data.get("event_id"):
            error(f"latest/{region}.json 缺少 event_id")


def validate_latest_tracks():
    """latest 分支的实时预测轨迹（可选文件，缺失不算错误）。"""
    for region in REGIONS:
        result = subprocess.run(
            ["git", "show", f"origin/latest:latest/track/{region}.jsonl.gz"],
            capture_output=True,
        )
        if result.returncode != 0:
            continue
        try:
            text = gzip.decompress(result.stdout).decode("utf-8")
        except Exception as e:  # noqa: BLE001
            error(f"latest/track/{region}.jsonl.gz 解压失败: {e}")
            continue
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            warning(f"latest/track/{region}.jsonl.gz 为空")
            continue
        last_ts = -1
        for index, line in enumerate(lines):
            try:
                record = json.loads(line)
            except Exception:  # noqa: BLE001
                error(f"latest/track/{region}.jsonl.gz 第 {index + 1} 行不是合法 JSON")
                break
            for key in ("ts", "event_id", "scores"):
                if key not in record:
                    error(f"latest/track/{region}.jsonl.gz 第 {index + 1} 行缺少 {key}")
                    break
            else:
                ts = record.get("ts") or 0
                if ts < last_ts:
                    warning(f"latest/track/{region}.jsonl.gz 时间戳未递增（第 {index + 1} 行）")
                last_ts = ts
                if not isinstance(record.get("scores"), dict) or not record["scores"]:
                    error(f"latest/track/{region}.jsonl.gz 第 {index + 1} 行 scores 为空")
                    break


def main() -> int:
    archive_count = validate_archive()
    validate_index(archive_count)
    validate_latest()
    validate_latest_tracks()
    print(f"归档活动数: {archive_count}")
    print(f"错误: {len(ERRORS)}，警告: {len(WARNINGS)}")
    if WARNINGS:
        for item in WARNINGS:
            print(f"警告: {item}")
    if ERRORS:
        print("数据校验失败")
        return 1
    print("数据校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
