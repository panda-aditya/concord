# The 5-minute video: script and shot list

A recording plan for the submission video (PLAN.md section 15). Every shot uses something in this repo, and every number on screen comes from a committed report, so the video and the README can't disagree. Times are targets; the whole thing should land just under five minutes.

## Before recording

1. Start Ollama with the agent's model (`ollama run qwen3.5:9b`, then exit the prompt), so the `realistic` demo run gets the agent.
2. From a clean clone, run the demo with the agent switched on. It builds everything, prints the two run ids and serves the dashboard on http://127.0.0.1:3000:

   ```bash
   DEMO_AGENT=1 scripts/demo.sh
   ```

   It generates the same two months every time (`realistic`, seed 42, 2,000 orders; `hard`, seed 7, 1,000 orders), so the records named below exist in every run of it. The `hard` month is recorded with the model server switched off on purpose.
3. Open these tabs in advance: the dashboard, `README.md` on GitHub (for the charts), and a terminal in the repo.
4. Close anything that shows personal details: notifications, other tabs, the shell prompt's user name.

## Shots

### 0:00–0:30 The pain

- **Show:** the README's opening lines, then the three input files side by side (`ledger.csv`, `recon.json`, `bank.csv` from `.concord/demo/realistic`).
- **Say:** A merchant on Razorpay sees their money in three places: their own books, Razorpay's settlements, and the bank. Settlements are net of fees, GST and refunds; bank credits are batched, and their narrations are messy. Finance teams reconcile this by hand, in spreadsheets, every month.

### 0:30–1:30 A live run on a realistic month

- **Show:** the terminal running `uv run concord match .concord/demo/realistic --agent` (about 4,400 records: 2,000 orders across three sources; the model's replies are cached from the demo, so it's quick), then the dashboard's **Run overview** for the `realistic` run: the stage funnel, match rate, precision, money reconciled against money left in exceptions, and throughput.
- **Say:** Deterministic stages first: exact keys, then fee, GST and refund arithmetic, then subset-sum for batched bank credits. Every accepted match has to pass an invariant gate: it must balance to the paisa, and no record can be used twice. What's left goes to a bounded agent, and then to a person.
- **Numbers to quote:** the `realistic` row of the README's results table (match rate with the agent, ceiling, precision).

### 1:30–2:30 One hard case it gets right

- **Show:** the **Match explorer**: search `bnk_000100`. It's a ₹35,508.61 bank credit paid by two settlements, and its narration's UTR is one character off from the settlement's.
- **Say:** No exact key matches here: the UTR in the bank narration is garbled. Concord finds the settlements whose total is exactly the credit, uses the near-miss UTR as an anchor, and checks that only one set of settlements fits. The arithmetic panel shows it balances to the paisa, and the gate accepted it with the evidence attached.

### 2:30–3:15 One it refuses, and the model going down

- **Show:** the **Review queue** for the `hard` run, sorted by money at risk. Pick the **Batched credit ambiguous** category and open that exception: a ₹1,65,383.85 credit where two different sets of settlements fit exactly.
- **Say:** Here two answers balance. Concord doesn't guess: it hands it to a person with both options. This month was also run with the model server down: the agent's cases are marked "agent unavailable" and go to review, and every deterministic match still stands. Nothing depends on the model being up.
- **Show:** click **Accept** or **Reject** on one exception, then the **Audit log** (**Latest**) with the new review event at the end.

### 3:15–4:15 The evaluation

- **Show:** the README's **Results** section: the ablation chart, then the noise-sweep chart, then the scale chart.
- **Say:**
  - Every number is measured against ground truth from the synthetic generator. The ablation chart uses held-out seeds never used for tuning: 20 datasets of 2,000 orders per difficulty.
  - The ablation chart shows what each layer adds; the dashed line is the ceiling, because some records really are exceptions.
  - The agent closes most of the gap on the hard presets, and its false-accept rate stays under half a percent.
  - The sweep raises one kind of noise at a time, five datasets per point, and shows which costs the most. The scale run is one dataset at about 1k, 10k and 100k records.
  - The unresolved list isn't hidden: the held-out report lists what's left and why.

### 4:15–5:00 Audit, principles, next

- **Show:** the terminal running `uv run concord replay <run_id> --db .concord/demo/runs.db` (byte-identical), then `uv run concord verify <run_id> --db .concord/demo/runs.db`.
- **Say:** Every decision is in a hash-chained audit log; a run can be rebuilt from the log alone, byte for byte, and editing any event breaks the chain. The principles: money is integer paise, the gate decides and not the model, and Concord never moves money. Next: a live Razorpay account instead of test mode, and a bank-statement connector.

## After recording

- Upload the video (unlisted is enough) and put its link in the README's first section.
- Check the numbers you said against the README's results block.
