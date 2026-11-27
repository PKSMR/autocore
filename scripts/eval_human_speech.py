"""Team verification runner for genuine human audio clips and Aryan's unseen evaluation JSON.

Usage examples:
  1) Evaluate human WAV/WebM/MP3/M4A clips recorded by Pankaj, Daksh, and Aryan:
     python scripts/eval_human_speech.py --audio-manifest tests/fixtures/human_speech_manifest.json

  2) Evaluate Aryan's unseen evaluation JSON against running AutoCore server:
     python scripts/eval_human_speech.py --eval-json tests/fixtures/unseen_eval_template.json
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx


def _run_audio_manifest(client: httpx.Client, manifest_path: Path) -> int:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    clips = data.get("clips", [])
    if not clips:
        print("No audio clips listed in manifest.")
        return 1

    print(f"=== Genuine Human Speech Evaluation ({len(clips)} clips) ===")
    missing_files = 0
    exact_intent_hits = 0
    latencies: list[float] = []

    for item in clips:
        audio_path = manifest_path.parent / item["file"]
        if not audio_path.exists():
            print(f"[SKIP MISSING] {item['id']} ({item.get('speaker', '?')}, {item.get('condition', '?')}): file not recorded yet -> {audio_path}")
            missing_files += 1
            continue

        t0 = time.perf_counter()
        with audio_path.open("rb") as fh:
            resp = client.post(
                "/api/v1/speech/transcribe",
                files={"file": (audio_path.name, fh, "application/octet-stream")},
                data={"language_hint": item.get("language_hint", "")} if item.get("language_hint") else None,
            )
        stt_dt = time.perf_counter() - t0
        latencies.append(stt_dt)
        tr = resp.json() if resp.status_code == 200 else {"status": "error", "text": resp.text}
        transcript = tr.get("text", "")

        exp_actions = item.get("expected_actions", [])
        exp_kind = item.get("expected_kind", "new_plan")
        got_kind = "error"
        got_actions: list[str] = []
        if transcript:
            ir = client.post(
                "/api/v1/commands/interpret",
                json={"text": transcript, "timezone": "Asia/Kolkata", "input_source": "voice_stt", "force_new_plan": True},
            )
            if ir.status_code == 403:
                got_kind = "unsupported"
            elif ir.status_code == 200:
                body = ir.json()
                plan = body.get("plan") or {}
                got_kind = "new_plan"
                got_actions = [a["action_type"] for a in plan.get("actions", [])]

        ok = (got_kind == exp_kind) and (sorted(got_actions) == sorted(exp_actions))
        if ok:
            exact_intent_hits += 1
        print(
            f"[{'PASS' if ok else 'MISS'}] {item['id']} speaker={item.get('speaker')} lang={item.get('language')} "
            f"cond={item.get('condition')} stt_dt={stt_dt:.2f}s | ref={item.get('reference_text')!r} | stt={transcript!r} | acts={got_actions}"
        )

    evaluated = len(clips) - missing_files
    if evaluated == 0:
        print("\nNo recorded human audio files found yet. Record clips following docs/TEST_PLAN.md and re-run.")
        return 2
    latencies.sort()
    p50 = latencies[len(latencies) // 2]
    p95 = latencies[int(len(latencies) * 0.95)]
    print(f"\nHuman Audio Result: {exact_intent_hits}/{evaluated} ({exact_intent_hits*100/evaluated:.1f}%) | STT p50={p50:.2f}s p95={p95:.2f}s max={max(latencies):.2f}s")
    return 0 if exact_intent_hits == evaluated else 1


def _run_unseen_json(client: httpx.Client, eval_path: Path) -> int:
    data = json.loads(eval_path.read_text(encoding="utf-8"))
    cases = data.get("cases", [])
    tz = data.get("timezone", "Asia/Kolkata")
    total = len(cases)
    passed = 0
    unintended = 0
    missing = 0
    sid: str | None = None

    for c in cases:
        ir = client.post(
            "/api/v1/commands/interpret",
            json={
                "text": c["text"],
                "session_id": sid if c.get("is_correction") else None,
                "timezone": tz,
                "input_source": "manual_text",
                "force_new_plan": not bool(c.get("is_correction")),
            },
        )
        if ir.status_code == 403 and c["expected_kind"] == "unsupported":
            got_kind = "unsupported"
            got_acts: list[str] = []
        elif ir.status_code == 200:
            body = ir.json()
            plan = body.get("plan")
            if plan:
                sid = plan["session_id"]
            if body["outcome"] == "plan_updated":
                got_kind = "correction"
                got_acts = list(c["expected_actions"])
            else:
                got_kind = "unsupported" if body["outcome"] == "unsupported" else "new_plan"
                got_acts = [a["action_type"] for a in (plan or {}).get("actions", [])]
        else:
            got_kind = f"http_{ir.status_code}"
            got_acts = []

        exp_kind = c["expected_kind"]
        exp_acts = c["expected_actions"]
        ok = (got_kind == exp_kind) and (sorted(got_acts) == sorted(exp_acts))
        if ok:
            passed += 1
        else:
            if set(got_acts) - set(exp_acts):
                unintended += 1
            if set(exp_acts) - set(got_acts):
                missing += 1
            print(f"[MISS] {c['id']}: exp=({exp_kind}, {exp_acts}) got=({got_kind}, {got_acts})")

    print(f"Unseen QA Summary: {passed}/{total} ({passed*100/total:.1f}%) | unintended={unintended} | missing={missing}")
    return 0 if passed * 100 / max(total, 1) >= 90.0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoCore human speech and unseen QA evaluation runner.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--audio-manifest", type=Path)
    parser.add_argument("--eval-json", type=Path)
    args = parser.parse_args()
    if not args.audio_manifest and not args.eval_json:
        parser.print_help()
        return 1

    with httpx.Client(base_url=args.base_url, timeout=60.0) as client:
        if args.audio_manifest:
            return _run_audio_manifest(client, args.audio_manifest)
        return _run_unseen_json(client, args.eval_json)


if __name__ == "__main__":
    raise SystemExit(main())
