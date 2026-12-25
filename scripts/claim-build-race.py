#!/usr/bin/env python3
"""First-runner-wins race coordinator for dual macOS Intel build workflows.

Runs as the first step on the runner (so this run is already "claimed").
- Any competing build run still `queued` is cancelled immediately.
- If a competing build run is already `in_progress` with a smaller run id,
  this run cancels itself so only one Actions job is ever occupied.
Uses only the built-in GITHUB_TOKEN with `actions: write`.
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
SELF_ID = int(os.environ.get("GITHUB_RUN_ID", "0"))
WORKFLOW_PREFIX = "Build iOS17 IPA"


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + TOKEN,
            "User-Agent": "DYduo-build-race",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(r, timeout=25) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def cancel(run_id):
    try:
        req("POST", f"/repos/{REPO}/actions/runs/{run_id}/cancel")
        print(f"RACE: cancelled run {run_id}")
    except urllib.error.HTTPError as e:
        if e.code == 409:
            print(f"RACE: run {run_id} already completed, skip")
        else:
            raise


def main():
    if not TOKEN or not REPO or not SELF_ID:
        print("RACE: missing GITHUB_TOKEN / GITHUB_REPOSITORY / GITHUB_RUN_ID", file=sys.stderr)
        sys.exit(2)

    runs = req("GET", f"/repos/{REPO}/actions/runs?per_page=50")["workflow_runs"]
    rivals = [
        r for r in runs
        if r["id"] != SELF_ID
        and r["name"].startswith(WORKFLOW_PREFIX)
        and r["status"] in ("queued", "in_progress")
    ]
    if not rivals:
        print(f"RACE: run {SELF_ID} won, no competing build runs")
        return

    # 若已有更早接取的对手正在构建，本 run 立刻让位，避免占用两个任务数
    older_active = [r for r in rivals if r["status"] == "in_progress" and r["id"] < SELF_ID]
    if older_active:
        print(f"RACE: run {older_active[0]['id']} already claimed; yielding run {SELF_ID}")
        cancel(SELF_ID)
        sys.exit(3)

    # 本 run 已接取：结束所有仍处于排队状态（未接取）的对手
    for r in sorted(rivals, key=lambda x: x["id"]):
        if r["status"] == "queued":
            cancel(r["id"])
        elif r["status"] == "in_progress" and r["id"] > SELF_ID:
            # 极端并发下双方都已接取：由 run id 较小者收尾，较大者自行退出
            cancel(r["id"])
    print(f"RACE: run {SELF_ID} claimed the build slot")


if __name__ == "__main__":
    main()
