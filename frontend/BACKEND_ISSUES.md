# AutoCore Backend Issues Reported by Frontend

## [HIGH] `meridiem` clarification resolves `"8:00 PM"` to `10:00 PM` when `start_at_utc` is initially `None`

- **Severity:** High (incorrect appointment/reminder timestamp scheduled)
- **Status:** **RESOLVED** (fixed in `4de0f0e` / `main` checkpoint `78631bb`; verified by `backend/tests/test_meridiem_and_time_regression.py` and `frontend/e2e/zz_meridiemClarification.spec.ts`)
- **Relevant Source Files:**
  - `backend/app/planning/engine.py` (`_create_clarification_if_needed`, lines 121–151)
  - `backend/app/services/plans.py` (`resolve_clarification`, lines 260–276)

### Root Cause
When a user enters an ambiguous time such as `"Tomorrow 8 o'clock dentist appointment add karo"`, `create_plan_from_intelligence` stores `start_at_utc = None` with `time_ambiguous = True` and creates a `ClarificationRecord` with `field_name = "meridiem"` and options `"8:00 AM (Morning)"` (`"am"`) / `"8:00 PM (Evening)"` (`"pm"`).  
During resolution in `resolve_clarification` (`backend/app/services/plans.py`, lines 264–273):

```python
existing_start = params.get("start_at_utc")
if existing_start:
    ...
else:
    dt_res = resolve_datetime(f"tomorrow 10 {mer}", now_utc, plan.timezone)
    new_utc = dt_res.start_at_utc or now_utc
```

Because `params.get("start_at_utc")` is `None`, execution always enters the `else` branch and **hardcodes hour `10`** (`f"tomorrow 10 {mer}"`) instead of recovering the parsed hour/minute (`8:00`) from the clarification question/options or persisted action hints.

### Exact Reproduction Evidence (Isolated DB, `Asia/Kolkata`)

1. **Initial Interpretation Request (`POST /api/v1/commands/interpret`):**
   ```json
   {
     "text": "Tomorrow 8 o'clock dentist appointment add karo",
     "timezone": "Asia/Kolkata",
     "input_source": "manual_text",
     "force_new_plan": true
   }
   ```

2. **Initial Response Excerpt:**
   - `outcome`: `"clarification_needed"`
   - `plan.id`: `"pln_4b071e46ff784d1d"`, `plan.current_version`: `1`, `plan.timezone`: `"Asia/Kolkata"`
   - `action.id`: `"act_27975213b93645e4"`, `action.params.start_at_utc`: `null`, `action.params.time_ambiguous`: `true`
   - `pending_clarifications[0]`:
     - `id`: `"clr_c232f50512f843a1"`
     - `field_name`: `"meridiem"`
     - `question`: `"Time '8:00' is ambiguous (AM or PM not specified)."`
     - `options`: `[{"value": "am", "label": "8:00 AM (Morning)"}, {"value": "pm", "label": "8:00 PM (Evening)"}]`

3. **Clarification Resolution Request (`POST /api/v1/plans/pln_4b071e46ff784d1d/clarifications/clr_c232f50512f843a1/resolve`):**
   ```json
   {
     "plan_version": 1,
     "selected_option_value": "pm"
   }
   ```

4. **Returned Action Parameters (`plan.current_version = 2`):**
   - `params.start_at_utc`: `"2026-11-28T16:30:00Z"` (**2026-11-28 10:00 PM IST**)
   - `params.end_at_utc`: `"2026-11-28T17:30:00Z"` (**2026-11-28 11:00 PM IST**)
   - `human_description`: `"Create local calendar event 'Dentist Appointment' on 28 Nov 2026 at 10:00 PM IST (60 min)."`

5. **Expected vs Actual:**
   - **Expected timestamp:** `2026-11-28T14:30:00Z` (`2026-11-28 8:00 PM IST` in `Asia/Kolkata`)
   - **Actual timestamp:** `2026-11-28T16:30:00Z` (`2026-11-28 10:00 PM IST` in `Asia/Kolkata`)

### Suggested Fix for Backend Owner (Pankaj)
Preserve the ambiguous hour/minute (and date if resolved) or parse the hour/minute from `clr.options` / `source_transcript` in `resolve_clarification` when `existing_start` is `None`, rather than hardcoding `"tomorrow 10 {mer}"`.
