"""In-memory ledger used by the payments simulator."""

import threading


class InsufficientFunds(Exception):
    pass


class Ledger:
    def __init__(self, balances):
        self._balances = dict(balances)
        self._locks = {account: threading.Lock() for account in balances}

    def balance(self, account):
        with self._locks[account]:
            return self._balances[account]

    def total(self):
        return sum(self._balances.values())

    def transfer(self, src, dst, amount):
        if amount <= 0:
            raise ValueError("amount must be positive")

        with self._locks[src]:
            with self._locks[dst]:
                if self._balances[src] < amount:
                    raise InsufficientFunds(
                        f"{src} holds {self._balances[src]}, needs {amount}"
                    )
                self._balances[src] -= amount
                self._balances[dst] += amount
        return True
