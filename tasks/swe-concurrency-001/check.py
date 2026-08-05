"""Grade the ledger fix: no deadlock, no lost updates, same public API.

The stress workers are daemon threads joined with a timeout, so a deadlocked
submission is reported as a deadlock instead of hanging the sandbox.
"""

import random
import threading

from verdict import Checks, guard, load_module, require

ACCOUNTS = {f"acct-{i}": 1000 for i in range(6)}
N_THREADS = 12
TRANSFERS_PER_THREAD = 400
JOIN_TIMEOUT_S = 20.0


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    Ledger = require(solution, "Ledger")
    InsufficientFunds = getattr(solution, "InsufficientFunds", Exception)

    # ------------------------------------------------------------- functional
    single = Ledger(dict(ACCOUNTS))
    checks.run("transfer moves money between accounts",
               lambda: (single.transfer("acct-0", "acct-1", 250),
                        single.balance("acct-0") == 750,
                        single.balance("acct-1") == 1250)[1:] == (True, True))
    checks.run("total is conserved by a transfer", lambda: single.total() == 6000)

    def rejects_overdraft():
        try:
            single.transfer("acct-2", "acct-3", 10**6)
        except InsufficientFunds:
            return True
        except Exception:
            return False
        return False

    checks.run("overdraft raises InsufficientFunds", rejects_overdraft, weight=2.0)

    def rejects_bad_amount():
        try:
            single.transfer("acct-2", "acct-3", 0)
        except ValueError:
            return True
        except Exception:
            return False
        return False

    checks.run("non-positive amount raises ValueError", rejects_bad_amount)

    def overdraft_is_atomic():
        before = (single.balance("acct-2"), single.balance("acct-3"))
        try:
            single.transfer("acct-2", "acct-3", 10**6)
        except Exception:
            pass
        return (single.balance("acct-2"), single.balance("acct-3")) == before

    checks.run("a rejected transfer leaves both balances untouched",
               overdraft_is_atomic, weight=2.0)

    # ----------------------------------------------------------- concurrency
    ledger = Ledger(dict(ACCOUNTS))
    names = list(ACCOUNTS)
    errors: list[str] = []
    barrier = threading.Barrier(N_THREADS)

    def worker(seed: int) -> None:
        rng = random.Random(seed)
        try:
            barrier.wait(timeout=10)
        except threading.BrokenBarrierError:
            return
        for _ in range(TRANSFERS_PER_THREAD):
            src, dst = rng.sample(names, 2)
            try:
                ledger.transfer(src, dst, rng.randint(1, 40))
            except InsufficientFunds:
                pass
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")
                return

    threads = [threading.Thread(target=worker, args=(i,), daemon=True)
               for i in range(N_THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=JOIN_TIMEOUT_S)

    stuck = [t for t in threads if t.is_alive()]
    checks.add(
        f"{N_THREADS} concurrent threads finish without deadlocking",
        not stuck,
        weight=6.0,
        note=f"{len(stuck)} thread(s) still blocked after {JOIN_TIMEOUT_S}s" if stuck else "",
    )
    checks.add("no unexpected exceptions during the stress run", not errors,
               weight=2.0, note="; ".join(errors[:3]))

    if not stuck:
        checks.add("money is conserved under concurrency",
                   ledger.total() == sum(ACCOUNTS.values()), weight=4.0,
                   note=f"total={ledger.total()} expected={sum(ACCOUNTS.values())}")
        negatives = [a for a in names if ledger.balance(a) < 0]
        checks.add("no account went negative", not negatives, weight=3.0,
                   note=f"negative: {negatives}")

    checks.report()


if __name__ == "__main__":
    with guard("swe-concurrency-001 checker"):
        main()
