# Colleague

Hand a task to Ground Control's office VM (`gc-office`) and get back finished files, scripted checks and a report.

```
python colleague.py run "Make out/budget.xlsx from in/expenses.csv ..." --file C:\path\expenses.csv
python colleague.py status
python colleague.py stop <task-id>
python suite.py make   # inputs + checkers for the 10-task office suite
python suite.py run    # heavy: one VM checkpoint + one worker per task; run when the laptop is idle
```

**How a run works**
1. The VM is started if needed and its address re-registered (`vm/register_office.ps1`).
2. A Hyper-V checkpoint `colleague-<id>` is taken (the last 3 are kept).
3. Inputs go to the VM work folder `C:\gc\work\<id>\in` through Ground Control's `file_put`.
4. A background Claude Code worker (`claude -p`, the user's subscription, no API key) runs with
   `--strict-mcp-config` (only the `office` server), `--permission-mode dontAsk`, `--allowedTools mcp__office`
   and every built-in tool disallowed: it cannot touch the laptop, the shell or the web.
5. It builds files with scripts in the VM (`run_script`: openpyxl, python-docx, pandas, `gcwork`), uses the
   screen only when the app itself is needed, verifies with `gcwork.check`, writes `out/CHECKS.json` and `out/REPORT.md`.
6. Outputs are copied to `%USERPROFILE%\colleague\tasks\<id>\out`, plus a final VM screenshot.
7. Verdict: the suite's own checker if given, else the worker's CHECKS.json. FAIL restores the checkpoint.
8. A Windows notification says PASS or FAIL.

**VM-side pieces** (copied in by `vm/setup_workbench.ps1`): `server/workbench.py` (run_script, file_put,
file_get, file_list; only when `LOCAL_SCREEN_WORKBENCH=1`, never on the user's PC), `server/worklib/gcwork.py`
(LibreOffice headless recalc/values/to_pdf with its own profile, checks), Python packages in `C:\gc\pylib`,
`vm/gc_hidden.ps1` (hidden launcher that restarts Ground Control if it exits).

**Laptop safety:** the VM uses 8 GB and 4 cores. While the user games or is on a call: `Save-VM gc-office`.
