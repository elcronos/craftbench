"""Price-span analytics for the trading dashboard.

The span of a day is the number of consecutive days, ending on that day, whose
price was less than or equal to that day's price.
"""


def stock_spans(prices):
    spans = []
    for i, price in enumerate(prices):
        span = 1
        j = i - 1
        while j >= 0 and prices[j] <= price:
            span += 1
            j -= 1
        spans.append(span)
    return spans
