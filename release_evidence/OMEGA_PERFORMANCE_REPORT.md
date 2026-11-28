# Operation Omega — Performance & Resource Report

**Runner:** `scripts/eval_omega_suite.py` (`9af0f0b`)  
**Host:** 12th Gen Intel Core i5-12500H (12 cores / 16 threads), 15.7 GB RAM, Windows 11, CPU-only  
**Models:** `LiquidAI/LFM3-1.7B-Q4_K_M.gguf` (`llama-server.exe` on `127.0.0.1:8089`, `-c 4096 -t 4`) + `Systran/faster-whisper-small` (`INT8`, CPU)

## 1. Latency Benchmarks

| Operation | Samples (`n`) | p50 (ms) | p95 (ms) | Max (ms) | Notes |
|---|---:|---:|---:|---:|---|
| `cold_app_startup` | 3 | `1367.78` | `1438.08` | `1438.08` | Fresh FastAPI + SQLite + Alembic init |
| `warm_app_startup` | 5 | `321.78` | `345.53` | `345.53` | Subsequent app startup |
| `deterministic_route_plan` | 15 | `22.77` | `85.73` | `85.73` | Stage B deterministic route + plan |
| `personal_data_retrieval` | 10 | `20.14` | `21.77` | `21.77` | Read-only SQLite retrieval |
| `clarification_roundtrip` | 5 | `79.77` | `88.19` | `88.19` | Clarification resolution + plan update |
| `approval` | 5 | `35.43` | `38.01` | `38.01` | Explicit approval record persistence |
| `execution` | 5 | `52.73` | `81.68` | `81.68` | 2-phase crash-safe local execution |
| `undo` | 5 | `24.37` | `55.74` | `55.74` | Bounded compensating undo |
| `lfm3_planning` (`local_llm`) | 10 | `4643.52` | `13158.08` | `13158.08` | Live CPU `llama-server.exe` inference |
| `speech_decode_transcribe` | 4 | `2196.47` | `2702.11` | `2702.11` | `faster-whisper-small` (`stt_01_en_quiet.mp3`, `stt_03_hi_quiet.mp3`) |
| `health_while_inference_and_speech` | 235 | `4.52` | `5.97` | `168.39` | Concurrent `/api/v1/health` polls against live `uvicorn`; `all_200=True` |

## 2. Resource Footprint
- **`llama-server.exe`:** startup `1755.51 ms`, RSS `1899.22 MB`.
- **Python runner process:** RSS `503.80 MB`, `tracemalloc` peak `13.16 MB`.
- **Event-Loop Responsiveness:** `235/235` concurrent `/api/v1/health` requests returned HTTP `200` (`p50=4.52ms`, `p95=5.97ms`) while live LLM inference and Whisper speech transcription executed on bounded worker threads.
