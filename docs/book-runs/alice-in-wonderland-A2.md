# Run report: Alice's Adventures in Wonderland

- Model: gemma4:31b (memory and judge: gemma4:31b)
- Level: A2
- Chunks: 35 of 35 done (0 reused from checkpoint)
- Passed all checks: 33 of 35 chunks (94.3%); 29 on the first try, 4 after one repair
- Repairs: 6
- Needs review: 2
- Tokens: 199,879 input, 64,430 output (real numbers from the API where it sent them)
- Model time: 3m; this run took 3m
- Estimate before the run: 241,608 input, 80,856 output

## Reading level

| | Source | Output |
|---|---|---|
| Flesch reading ease | 79.7 | 93.8 |
| Rare-word rate | 4.8% | 3.7% |

## Needs review

Search the book for `[not simplified]` to find blocks that kept their original text.

| Chunk | Chapter | Problems |
|---|---|---|
| 27 | CHAPTER IX. The Mock Turtle’s Story | name "Bill" missing in c11-b0070 |
| 31 | CHAPTER XI. Who Stole the Tarts? | sentence repeated inside the chunk: the white rabbit blew the trumpet three times |

## Warnings

- chunk 14: new names in output: Snake
