# Quote retry, local rehearsal (2026-12-28)

Model: `qwen2.5-coder:7b` through Ollama, config `demo/rehearsal.json`, the four synthetic demo files and the demo question. Ten consecutive runs, routing history reset before each. Not run on Nebius.

| Outcome | Runs |
|---|---|
| Every quote passed the first time | 6 |
| Failed first, passed after one retry | 3 |
| Failed, and the retry did not pass | 1 |

Three of the failures were the same log line quoted with a timestamp (22:20) that is not in the file. The retried answers passed the quote check but were not reviewed again, and passing does not make an answer good: at least one was thin and did not state the pool-size change as the cause. Ten runs of one small model on one synthetic case are not a benchmark.
