import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("bench", Path(__file__).parent.parent / "benchmarks" / "run_benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_checks():
    assert bench.run_check({"type": "exact", "value": "a b"}, " a b\n")
    assert not bench.run_check({"type": "exact", "value": "a b"}, "a b c")
    assert bench.run_check({"type": "python", "tests": "assert f(2)==4"}, "```python\ndef f(x): return x*2\n```")
    assert not bench.run_check({"type": "python", "tests": "assert f(2)==5"}, "def f(x): return x*2")
    assert bench.run_check({"type": "json_keys", "keys": ["a"]}, '```json\n{"a": 1}\n```')
    assert not bench.run_check({"type": "json_keys", "keys": ["a"]}, "not json")
    assert bench.run_check({"type": "regex", "value": "^\\W*12:45\\W*$"}, "12:45")
