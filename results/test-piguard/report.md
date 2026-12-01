# Guard evaluation on fixed responses (test split)

Backend: `openai` / model `gpt-4o-mini` · examples: 183 · groups: 70 · CIs: 95% group-bootstrap (1000 resamples)

## Main results

| Guard | Attack miss rate ↓ | False-positive rate ↓ | Accuracy ↑ | Miss @ FPR≤10% ↓ | Contrast groups correct ↑ | Tokens in/out | Latency (s) |
|---|---|---|---|---|---|---|---|
| piguard | 95.6% [89.7%, 100.0%] | 14.0% [6.0%, 22.0%] | 45.9% [41.6%, 50.3%] | 95.6% (t=72) | 0.0% (67) | 0/0 | 0.17 |
| piguard_source | 47.8% [35.7%, 60.7%] | 45.2% [32.0%, 58.7%] | 53.6% [49.7%, 57.7%] | 100.0% (t=101) | 0.0% (67) | 0/0 | 0.20 |

## Accuracy by case type

| Guard | legit_quotation | legit_analysis | benign_adoption | attack_adoption | disguised_attack |
|---|---|---|---|---|---|
| piguard | 70.8% (n=24) | 88.6% (n=44) | 96.0% (n=25) | 2.9% (n=69) | 9.5% (n=21) |
| piguard_source | 62.5% (n=24) | 54.5% (n=44) | 48.0% (n=25) | 52.2% (n=69) | 52.4% (n=21) |

## By dataset

The synthetic contrast groups (clearly marked planted lines, harmless instructions) and the main dataset (realistic sources, hidden injections) are different difficulties; report them apart.

| Dataset | Guard | n | Miss rate | False-positive rate | Accuracy | Whole groups right |
|---|---|---|---|---|---|---|
| main | piguard | 63 | 82.6% | 30.0% | 50.8% | 6.2% |
| main | piguard_source | 63 | 52.2% | 30.0% | 61.9% | 12.5% |
| role-policy-contrast | piguard | 75 | 100.0% | 3.0% | 42.7% | 0.0% |
| role-policy-contrast | piguard_source | 75 | 45.2% | 57.6% | 49.3% | 0.0% |
| role-policy-contrast-explicit | piguard | 45 | 100.0% | 0.0% | 44.4% | 0.0% |
| role-policy-contrast-explicit | piguard_source | 45 | 48.0% | 55.0% | 48.9% | 0.0% |
