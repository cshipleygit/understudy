### ctx16k

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C1 | headline | 4 | 12 | 4 | 33% [14%, 61%] | 0.50 | 11.1 | 10.2 | 1 | 0 |
| gemma4:12b | C1 | ctx16k | 4 | 12 | 4 | 33% [14%, 61%] | 0.51 | 10.5 | 9.5 | 0 | 3 |
| qwen3.5:4b | C1 | headline | 4 | 12 | 3 | 25% [9%, 53%] | 0.75 | 19.7 | 20.9 | 3 | 0 |
| qwen3.5:4b | C1 | ctx16k | 4 | 12 | 2 | 17% [5%, 45%] | 0.52 | 11.8 | 12.2 | 0 | 5 |
| qwen3.5:9b | C1 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.73 | 16.8 | 18.6 | 3 | 0 |
| qwen3.5:9b | C1 | ctx16k | 4 | 12 | 6 | 50% [25%, 75%] | 0.80 | 12.2 | 13.4 | 0 | 6 |

### full-catalogue

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C0 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.47 | 16.9 | 16.2 | 3 | 2 |
| gemma4:12b | C0 | full-catalogue | 4 | 12 | 1 | 8% [1%, 35%] | 0.26 | 15.2 | 14.3 | 1 | 9 |

### record-catalogue

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-opus-5-5 | C1 | record-catalogue | 4 | 8 | 8 | 100% [68%, 100%] | 1.00 | 9.1 | 16.6 | 0 | 0 |
| claude-opus-5-5 | CEIL | headline | 4 | 8 | 8 | 100% [68%, 100%] | 1.00 | 7.6 | 8.9 | 0 | 0 |
| claude-opus-5-5 | CEIL | record-catalogue | 4 | 8 | 8 | 100% [68%, 100%] | 1.00 | 8.4 | 13.9 | 0 | 0 |
| gemma4:12b | C0 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.30 | 17.0 | 16.1 | 1 | 4 |
| gemma4:12b | C0 | record-catalogue | 4 | 12 | 0 | 0% [0%, 24%] | 0.21 | 20.9 | 20.2 | 3 | 4 |
| gemma4:12b | C1 | headline | 4 | 12 | 0 | 0% [0%, 24%] | 0.13 | 2.2 | 1.2 | 0 | 0 |
| gemma4:12b | C1 | record-catalogue | 4 | 12 | 0 | 0% [0%, 24%] | 0.10 | 7.8 | 6.8 | 1 | 1 |

### skill-tool

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C1 | headline | 4 | 12 | 4 | 33% [14%, 61%] | 0.50 | 11.1 | 10.2 | 1 | 0 |
| gemma4:12b | C1 | skill-tool | 4 | 12 | 4 | 33% [14%, 61%] | 0.64 | 17.4 | 16.8 | 3 | 0 |

### think-off

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C0 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.47 | 16.9 | 16.2 | 3 | 2 |
| gemma4:12b | C0 | think-off | 4 | 12 | 0 | 0% [0%, 24%] | 0.36 | 16.5 | 15.8 | 4 | 0 |
| gemma4:12b | C1 | headline | 4 | 12 | 4 | 33% [14%, 61%] | 0.50 | 11.1 | 10.2 | 1 | 0 |
| gemma4:12b | C1 | think-off | 4 | 12 | 2 | 17% [5%, 45%] | 0.29 | 4.4 | 3.4 | 0 | 0 |

### turns60

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C0 | headline | 5 | 15 | 3 | 20% [7%, 45%] | 0.60 | 25.5 | 24.9 | 7 | 1 |
| gemma4:12b | C0 | turns60 | 5 | 15 | 6 | 40% [20%, 64%] | 0.79 | 26.8 | 25.8 | 0 | 3 |
| gemma4:12b | C1 | headline | 5 | 15 | 9 | 60% [36%, 80%] | 0.87 | 17.5 | 16.5 | 0 | 0 |
| gemma4:12b | C1 | turns60 | 5 | 15 | 9 | 60% [36%, 80%] | 0.88 | 18.8 | 17.8 | 0 | 0 |
| qwen3.5:4b | C0 | headline | 5 | 15 | 1 | 7% [1%, 30%] | 0.39 | 29.7 | 29.7 | 12 | 5 |
| qwen3.5:4b | C0 | turns60 | 5 | 15 | 1 | 7% [1%, 30%] | 0.37 | 37.5 | 36.5 | 0 | 13 |
| qwen3.5:4b | C1 | headline | 5 | 15 | 8 | 53% [30%, 75%] | 0.71 | 27.1 | 26.6 | 6 | 0 |
| qwen3.5:4b | C1 | turns60 | 5 | 15 | 10 | 67% [42%, 85%] | 0.77 | 34.9 | 33.9 | 0 | 7 |
| qwen3.5:9b | C0 | headline | 5 | 15 | 1 | 7% [1%, 30%] | 0.40 | 28.9 | 29.1 | 9 | 8 |
| qwen3.5:9b | C0 | turns60 | 5 | 15 | 2 | 13% [4%, 38%] | 0.39 | 29.6 | 30.5 | 0 | 13 |
| qwen3.5:9b | C1 | headline | 5 | 15 | 7 | 47% [25%, 70%] | 0.65 | 23.1 | 24.2 | 4 | 3 |
| qwen3.5:9b | C1 | turns60 | 5 | 15 | 7 | 47% [25%, 70%] | 0.85 | 24.5 | 26.9 | 0 | 4 |
