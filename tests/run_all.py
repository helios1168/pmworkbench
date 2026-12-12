"""Run every tests/test_*.py (each test_* callable); exit nonzero on any failure.
    python tests/run_all.py [-k substring]
"""
import importlib.util, os, sys, traceback

HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv):
    pat = argv[argv.index("-k") + 1] if "-k" in argv else None
    n_pass, failures = 0, []
    for f in sorted(f for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py")):
        spec = importlib.util.spec_from_file_location("tests." + f[:-3], os.path.join(HERE, f))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for k, fn in list(vars(mod).items()):
            full = f"{f}::{k}"
            if not (k.startswith("test_") and callable(fn)) or (pat and pat not in full):
                continue
            try:
                fn()
                n_pass += 1
                print(f"PASS  {full}")
            except Exception:
                failures.append(full)
                print(f"FAIL  {full}")
                traceback.print_exc()
    print(f"\n{n_pass} passed, {len(failures)} failed")
    if failures:
        print("failures:", *failures, sep="\n  ")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
