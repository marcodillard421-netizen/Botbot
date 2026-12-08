# CPM1 Change ID Fix (v11)

## What Was Updated
1. `cpm1_clone.py` (`web_bulk_clone`): Added out-of-memory (`MemoryError` / OOM) detection that sets a stop event, cancels pending tasks, runs garbage collection, caps default bulk concurrency safely, and returns `cancelled=True` with a clear cancellation message.
2. `main.py` (`api_bulk_clone`): Marks jobs with `status="cancelled"` when bulk clone is cancelled due to memory limits, prevents starting duplicate concurrent bulk clone jobs for the same user, and cleans up active job tracking.
3. `dashboard.html` (`resetProgressUI`, `pollJob`, `btnBulkClone`): Resets stale progress timers/fields before starting a new bulk clone, stops polling on `cancelled` status, and clearly labels `[CANCELLED]` states.
