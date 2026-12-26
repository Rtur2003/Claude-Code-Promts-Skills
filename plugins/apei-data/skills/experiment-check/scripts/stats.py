"""Distributions, tests, intervals, sample sizes, and sequential bounds for two-arm comparisons.

Only the Python standard library, 3.10 or newer. The tests compare the results with published examples, and
the values were checked against SciPy and statsmodels during development.
"""

import math
from statistics import NormalDist

NORMAL = NormalDist()
Z = NORMAL.inv_cdf


# ---------------------------------------------------------------- distributions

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
        return max(0.0, 1 - total * front)
    tiny = 1e-300  # continued fraction, by the method of Lentz
    b = x + 1 - a
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = 1 / ((an * d + b) or tiny)
        c = (b + an / c) or tiny
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return front * h


def chi_square_tail(statistic, freedom):
    return gamma_upper(freedom / 2, statistic / 2)


def beta_lower(a, b, x):
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0 or x >= 1:
        return float(x >= 1)
    if x > (a + 1) / (a + b + 2):
        return 1 - beta_lower(b, a, 1 - x)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)) / a
    tiny = 1e-300
    c, d = 1.0, 1 / ((1 - (a + b) * x / (a + 1)) or tiny)
    h = d
    for m in range(1, 10_000):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)), -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1 / ((1 + numerator * d) or tiny)
            c = (1 + numerator / c) or tiny
            h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return front * h


def t_two_sided(t, freedom):
    """P(|T| > |t|) for Student's t distribution."""
    return beta_lower(freedom / 2, 0.5, freedom / (freedom + t * t))


def solve(function, low, high, rounds=200):
    """The point where an increasing function crosses zero."""
    for _ in range(rounds):
        middle = (low + high) / 2
        if function(middle) < 0:
            low = middle
        else:
            high = middle
        if high - low <= 1e-13 * max(1.0, abs(high)):
            break
    return (low + high) / 2


def t_quantile(two_sided, freedom):
    """The value that |T| exceeds with the given probability."""
    if freedom > 1e6:
        return Z(1 - two_sided / 2)
    return solve(lambda t: two_sided - t_two_sided(t, freedom), 0, 1e4)


# ---------------------------------------------------------------- two proportions

def wilson(count, total, z):
    p, square = count / total, z * z
    middle, half = p + square / (2 * total), z * math.sqrt(p * (1 - p) / total + square / (4 * total * total))
    return (middle - half) / (1 + square / total), (middle + half) / (1 + square / total)


def newcombe(x1, n1, x2, n2, alpha=0.05):
    """Interval for p2 - p1 from the two Wilson intervals: Newcombe 1998, method 10. It stays inside [-1, 1] and works for small counts."""
    z = Z(1 - alpha / 2)
    p1, p2 = x1 / n1, x2 / n2
    (l1, u1), (l2, u2) = wilson(x1, n1, z), wilson(x2, n2, z)
    difference = p2 - p1
    return difference - math.hypot(p2 - l2, u1 - p1), difference + math.hypot(u2 - p2, p1 - l1)


def wald(x1, n1, x2, n2, alpha=0.05):
    p1, p2 = x1 / n1, x2 / n2
    half = Z(1 - alpha / 2) * math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    return p2 - p1 - half, p2 - p1 + half


def pooled_z(x1, n1, x2, n2):
    """(z, two-sided p) of the usual test for two proportions."""
    pooled = (x1 + x2) / (n1 + n2)
    error = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if not error:
        return 0.0, 1.0
    z = (x2 / n2 - x1 / n1) / error
    return z, math.erfc(abs(z) / math.sqrt(2))


def fisher(x1, n1, x2, n2):
    """Two-sided exact test: the sum over all tables that are no more likely than the observed one."""
    total, hits = n1 + n2, x1 + x2
    choose = lambda n, k: math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    low, high = max(0, hits - n2), min(hits, n1)
    logs = [choose(n1, k) + choose(n2, hits - k) - choose(total, hits) for k in range(low, high + 1)]
    limit = logs[x1 - low] + 1e-7
    return min(1.0, sum(math.exp(v) for v in logs if v <= limit))


def relative_interval(x1, n1, x2, n2, alpha=0.05):
    """Interval for p2 / p1 - 1 on the log scale, or None without events."""
    if not x1 or not x2:
        return None
    ratio = (x2 / n2) / (x1 / n1)
    half = Z(1 - alpha / 2) * math.sqrt(1 / x1 - 1 / n1 + 1 / x2 - 1 / n2)
    return ratio * math.exp(-half) - 1, ratio * math.exp(half) - 1


# ---------------------------------------------------------------- two means, ratios

def welch(m1, v1, n1, m2, v2, n2, alpha=0.05):
    """(difference, low, high, two-sided p, standard error); v is the variance of one unit."""
    a, b = v1 / n1, v2 / n2
    error = math.sqrt(a + b)
    difference = m2 - m1
    if not error:
        return difference, difference, difference, float(difference == 0), 0.0
    freedom = (a + b) ** 2 / (a * a / (n1 - 1) + b * b / (n2 - 1))
    half = t_quantile(alpha, freedom) * error
    return difference, difference - half, difference + half, t_two_sided(difference / error, freedom), error


class Moments:
    """Running mean, variance, and covariance of a numerator, a denominator, and an earlier value (Welford)."""

    def __init__(self):
        self.n, self.y, self.d, self.x = 0, 0.0, 0.0, 0.0
        self.yy = self.dd = self.yd = self.xx = self.xy = 0.0
        self.largest = 0.0

    def add(self, y, d=1.0, x=0.0):
        self.n += 1
        dy, dd, dx = y - self.y, d - self.d, x - self.x
        self.y += dy / self.n
        self.d += dd / self.n
        self.x += dx / self.n
        self.yy += dy * (y - self.y)
        self.dd += dd * (d - self.d)
        self.xx += dx * (x - self.x)
        self.yd += dy * (d - self.d)
        self.xy += dx * (y - self.y)
        self.largest = max(self.largest, abs(y))

    def variance(self):
        return self.yy / (self.n - 1) if self.n > 1 else 0.0

    def ratio(self):
        """(sum of numerators / sum of denominators, variance for one unit) by the delta method."""
        r = self.y / self.d
        var_y, var_d, cov = (v / (self.n - 1) for v in (self.yy, self.dd, self.yd))
        return r, max(0.0, var_y - 2 * r * cov + r * r * var_d) / (self.d * self.d)


# ---------------------------------------------------------------- power and sample size

def power_proportions(p1, p2, n1, n2, alpha=0.05):
    """Power of the two-sided pooled z test. The same formula as power.prop.test in R when n1 = n2."""
    pooled = (n1 * p1 + n2 * p2) / (n1 + n2)
    under_null = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    error = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    if not error:
        return 1.0
    return NORMAL.cdf((abs(p2 - p1) - Z(1 - alpha / 2) * under_null) / error)


def power_means(delta, sd, n1, n2, alpha=0.05):
    """Power of the two-sided t test: the noncentral t distribution, integrated over the estimated standard deviation."""
    freedom, shift = n1 + n2 - 2, abs(delta) / (sd * math.sqrt(1 / n1 + 1 / n2))
    limit = t_quantile(alpha, freedom)
    if freedom > 200_000:
        return NORMAL.cdf(shift - limit)
    spread = 1 / math.sqrt(2 * freedom)
    low, high, steps = max(1e-9, 1 - 10 * spread), 1 + 10 * spread, 400
    log_front = math.log(2) + freedom / 2 * math.log(freedom / 2) - math.lgamma(freedom / 2)
    total = 0.0
    for i in range(steps + 1):
        s = low + (high - low) * i / steps
        weight = 1 if i in (0, steps) else 4 if i % 2 else 2
        total += weight * math.exp(log_front + (freedom - 1) * math.log(s) - freedom * s * s / 2) * NORMAL.cdf(shift - limit * s)
    return total * (high - low) / steps / 3


def sample_size(power_at, power, start=2, most=10 ** 12):
    """The smallest n in the control arm that reaches the power; `power_at(n)` has to grow with n."""
    high = max(start, 4)
    while power_at(high) < power:
        high *= 2
        if high > most:
            raise ValueError("the effect is too small to find: more than 10^12 units would be needed")
    low = max(start, high // 2) if high > max(start, 4) else start
    while low < high:
        middle = (low + high) // 2
        if power_at(middle) < power:
            low = middle + 1
        else:
            high = middle
    return low


# ---------------------------------------------------------------- several comparisons

def holm(values):
    """Adjusted p-values that keep the chance of any false alarm under alpha."""
    order, result, highest = sorted(range(len(values)), key=values.__getitem__), [0.0] * len(values), 0.0
    for rank, index in enumerate(order):
        highest = max(highest, min(1.0, values[index] * (len(values) - rank)))
        result[index] = highest
    return result


def benjamini_hochberg(values):
    """Adjusted p-values that keep the share of false alarms among the findings under alpha."""
    order, result, lowest = sorted(range(len(values)), key=values.__getitem__, reverse=True), [0.0] * len(values), 1.0
    for position, index in enumerate(order):
        lowest = min(lowest, values[index] * len(values) / (len(values) - position))
        result[index] = lowest
    return result


# ---------------------------------------------------------------- looking more than once

def spend_obrien_fleming(share, alpha):
    """How much of alpha may be used after this share of the sample: Lan and DeMets 1983, O'Brien-Fleming type, for two sides."""
    return 0.0 if share <= 0 else alpha if share >= 1 else 4 * (1 - NORMAL.cdf(Z(1 - alpha / 4) / math.sqrt(share)))


def spend_pocock(share, alpha):
    return alpha * math.log(1 + (math.e - 1) * min(1.0, share))


def bounds(shares, alpha=0.05, spend=spend_obrien_fleming):
    """|z| limits for looks at the given shares of the planned sample. Armitage, McPherson, and Rowe's recursion:
    the density of the score process is carried from look to look by numerical integration."""
    limits, spent, density, before = [], 0.0, None, 0.0
    for share in shares:
        want = max(0.0, spend(share, alpha) - spent)
        step = math.sqrt(share - before)
        if density is None:
            leave = lambda z: 2 * (1 - NORMAL.cdf(z))
        else:
            points, weights, values = density

            def leave(z, scale=math.sqrt(share)):
                edge = z * scale
                return sum(w * v * (NORMAL.cdf((-edge - p) / step) + 1 - NORMAL.cdf((edge - p) / step)) for p, w, v in zip(points, weights, values))
        limit = solve(lambda z: want - leave(z), 0, 12, 60) if want > 1e-15 else 12.0
        limits.append(limit)
        spent += want
        edge, count = min(limit, 8.0) * math.sqrt(share), 400
        points = [-edge + 2 * edge * i / count for i in range(count + 1)]
        weights = [2 * edge / count / 3 * (1 if i in (0, count) else 4 if i % 2 else 2) for i in range(count + 1)]
        shape = lambda x, s: math.exp(-x * x / (2 * s * s)) / (s * math.sqrt(2 * math.pi))
        if density is None:
            values = [shape(p, step) for p in points]
        else:
            old = list(zip(*density))
            values = [sum(w * v * shape(p - q, step) for q, w, v in old) for p in points]
        density, before = (points, weights, values), share
    return limits


def always_valid_factor(share, alpha=0.05):
    """The multiple of the standard error for an interval that holds at every look at once: the asymptotic confidence sequence
    of Waudby-Smith, Arbour, Sinha, Kennedy, and Ramdas (2021), narrowest near the planned sample (share = 1)."""
    k = -2 * math.log(alpha) + math.log(-2 * math.log(alpha) + 1)
    seen = k * share
    return math.sqrt((1 + seen) / seen * math.log((1 + seen) / (alpha * alpha)))
