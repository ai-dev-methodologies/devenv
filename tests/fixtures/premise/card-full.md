# Question: how should the rules line carry an exception for the cache rebuild?

규칙 문장: `rules/sample-rules.md:4` 「- Keep recorded benchmark runs and their raw logs. Never rewrite or discard them unless a reviewer signs off.」
지키는 유형: Benchmark record
동작 유형: Cache file

The cache rebuild rewrites files under the benchmark folder. Which way should the rules line go?

1. Add an exception for the cache rebuild to the rules line.
2. Keep the rules line and move the cache files out of the benchmark folder.
