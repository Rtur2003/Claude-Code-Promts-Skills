"""p-values from test statistics, and which means and SDs whole-number data can have.

Only the Python standard library. The values were compared with SciPy during development.
"""

import math
from fractions import Fraction


def gamma_upper(a, x):
    """Regularized upper incomplete gamma function Q(a, x)."""
    if x <= 0:
        return 1.0
    front = math.exp(a * math.log(x) - x - math.lgamma(a))
    if x < a + 1:  # series for the lower part
        term = total = 1 / a
        n = a
        while abs(term) > abs(total) * 1e-16:
            n += 1
            term *= x / n
            total += term
        return min(1.0, max(0.0, 1 - total * front))
    tiny = 1e-300  # continued fraction, by the method of Lentz
    b = x + 1 - a
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 20_000):
        an = -i * (i - a)
        b += 2
        d = 1 / ((an * d + b) or tiny)
        c = (b + an / c) or tiny
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return min(1.0, front * h)


def beta_lower(a, b, x):
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0 or x >= 1:
        return float(x >= 1)
    if x > (a + 1) / (a + b + 2):
        return max(0.0, 1 - beta_lower(b, a, 1 - x))
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)) / a
    tiny = 1e-300
    c, d = 1.0, 1 / ((1 - (a + b) * x / (a + 1)) or tiny)
    h = d
    for m in range(1, 20_000):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)), -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1 / ((1 + numerator * d) or tiny)
            c = (1 + numerator / c) or tiny
            h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return min(1.0, front * h)


def p_value(kind, value, freedom=()):
    """Two-sided for t, r, and z; the upper tail for F, chi-square, and Q, which is what programs print. NaN when it is not defined."""
    value = abs(value)
    if kind == "z":
        return math.erfc(value / math.sqrt(2))
    if not freedom or any(d <= 0 for d in freedom):
        return math.nan
    if kind == "r":
        if value >= 1:
            return 0.0
        return beta_lower(freedom[0] / 2, 0.5, 1 - value * value)
    if kind == "t":
        return beta_lower(freedom[0] / 2, 0.5, freedom[0] / (freedom[0] + value * value))
    if kind == "F":
        return beta_lower(freedom[1] / 2, freedom[0] / 2, freedom[1] / (freedom[1] + freedom[0] * value))
    return gamma_upper(freedom[0] / 2, value / 2)


# ---------------------------------------------------------------- whole-number data

def rounding(text):
    """(value, half a unit of the last digit) as fractions, for a number as it was printed, with a point as decimal mark."""
    places = len(text.partition(".")[2])
    return Fraction(text), Fraction(1, 2 * 10 ** places)


def possible_sums(mean, count):
    """The whole-number sums of `count` answers whose mean is printed as `mean`. A tie may go either way."""
    value, half = rounding(mean)
    return range(math.ceil((value - half) * count), math.floor((value + half) * count) + 1)


def nearest_means(mean, count):
    """The two means next to the printed one that `count` whole numbers can have, as text."""
    value, places = Fraction(mean), len(mean.partition(".")[2])
    low = math.floor(value * count)
    return tuple(f"{float(Fraction(s, count)):.{places}f}" for s in (low, low + 1))


def possible_sd(mean, sd, count):
    """Whether whole numbers can have this mean and this SD together. The sum of squares has to be a whole number, not smaller than for
    the most even spread, and odd when the sum is odd. The SD may divide by n - 1 or by n. True for fewer than five answers, where more
    combinations are impossible than these rules show."""
    if count < 5:
        return True
    value, half = rounding(sd)
    low, high = max(Fraction(0), value - half) ** 2, (value + half) ** 2
    for total in possible_sums(mean, count):
        each, rest = divmod(total, count)
        least = (count - rest) * each * each + rest * (each + 1) ** 2
        for divisor in (count - 1, count):
            base = Fraction(total * total, count)
            first = max(least, math.ceil(divisor * low + base))
            first += (first - total) % 2
            if first <= divisor * high + base:
                return True
    return False
