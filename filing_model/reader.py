"""Turn one filed statement into the model's lines.

Filings carry their own addition tree: each row names the total it rolls up into and whether it adds or
subtracts. The reader starts at each total and walks down, so nothing is counted twice, and stops as soon
as it reaches a line the model uses. Whatever it doesn't recognize lands in an "other" line.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations, product

from filing_model import lines as L

MILLION = 1_000_000
TOLERANCE = 0.6  # $ millions; filings round each line
WHOLE_MILLION_TOLERANCE = 2.5


@dataclass
class Value:
    amount: float
    label: str
    period: str
    accession: str
    url: str
    components: list = field(default_factory=list)  # [(filed label, amount)]
    manual: bool = False
    page: str | None = None


def tag(row):
    return row["concept"].split("_", 1)[-1]


def tolerance_for(amounts):
    """How far a sum may miss. Figures filed in whole millions each carry up to half a million of rounding."""
    whole = all(abs(a - round(a)) < 1e-6 for a in amounts)
    return WHOLE_MILLION_TOLERANCE if whole else TOLERANCE


class Statement:
    """One statement for one period, as a tree."""

    def __init__(self, name, rows, day, filing):
        self.name, self.day, self.filing = name, day, filing
        self.rows, seen = [], set()
        for row in rows:
            if day not in row["values"] or (row["concept"], row["values"][day]) in seen:
                continue  # not filed for this period, or printed twice
            seen.add((row["concept"], row["values"][day]))
            self.rows.append(row)
        self.tags = [tag(r) for r in self.rows]
        self.amounts = [r["values"][day] / MILLION for r in self.rows]
        self.tolerance = tolerance_for([a for a, t in zip(self.amounts, self.tags)
                                        if not re.search("Shares|PerShare|PerBasic|PerDiluted", t)])
        self.kids, self.loose_kids = defaultdict(list), defaultdict(list)
        self._infer_tree()
        self._link()
        self._signed, self.dropped = {}, {}
        self._fill_totals()

    def _fill_totals(self):
        """A subtotal filed with no pieces, beside loose rows that add up to it, is made of them."""
        for i in list(self.loose_kids):
            loose = self.loose_kids[i]
            for j in self.kids[i]:
                if self.kids[j] or self.loose_kids[j] or len(loose) < 3:
                    continue
                starts = [k for k in range(j) if k not in self.parent and re.search(r"^(NetIncomeLoss|ProfitLoss)$", self.tags[k])]
                for extra in ([], starts[:1]):
                    pieces = extra + [k for k in loose if k not in extra]
                    if abs(sum(self.amounts[k] for k in pieces) - self.amounts[j]) <= self.tolerance:
                        self._attach(pieces, j)
                        self.loose_kids[i] = []
                        break

    def _attach(self, rows, total):
        for k in rows:
            self.rows[k] = {**self.rows[k], "weight": 1.0}
            self.parent[k] = total
        self.kids[total] = list(rows)

    def _link(self):
        place = {}
        for i, row in enumerate(self.rows):
            place.setdefault(row["concept"], i)
        self.parent = {}
        for i, row in enumerate(self.rows):
            up = place.get(row.get("parent"))
            if up is not None and up != i and not self._above(up, i):
                self.parent[i] = up
                (self.kids if row.get("weight") is not None else self.loose_kids)[up].append(i)
        # A row whose total isn't on the page may belong to the next total below it.
        for i, row in enumerate(self.rows):
            if i in self.parent or re.search(L.NEVER_ATTACH, self.tags[i]):
                continue
            below = next((j for j in range(i + 1, len(self.rows)) if re.search(L.TOTALS[self.name], self.tags[j])
                          and not self._above(j, i)), None)
            if below is not None:
                self.parent[i] = below
                self.loose_kids[below].append(i)

    def _infer_tree(self):
        """Some filings leave out part of the tree, and a few all of it. Rebuild what's missing: a row that
        equals the unattached rows above it is their total."""
        concepts = {r["concept"] for r in self.rows}
        totals = {r.get("parent") for r in self.rows}
        waiting = []
        for i, amount in enumerate(self.amounts):
            if re.search("Shares|PerShare|PerBasic|PerDiluted", self.tags[i]):
                continue
            if self.rows[i].get("parent") in concepts:
                continue
            if self.rows[i]["concept"] in totals:  # its pieces are known already
                waiting = [i] if re.search(L.TOTALS[self.name], self.tags[i]) else [*waiting, i]
                continue
            total = re.search(L.TOTALS[self.name], self.tags[i])
            pieces = None
            for size in range(2, len(waiting) + 1):
                group = waiting[-size:]
                minus = tuple(-1 if self.amounts[g] > 0 and re.search("^Accumulated(Dep|Amort)", self.tags[g]) else 1
                              for g in group)
                choices = [minus]
                if total and size <= 9:
                    choices += [(1, *signs) for signs in product((-1, 1), repeat=size - 1)]
                if sum(abs(self.amounts[g]) > self.tolerance for g in group) < 2:
                    continue
                fits = [c for c in choices if abs(amount) > 4 * self.tolerance and abs(
                    sum(k * self.amounts[g] for k, g in zip(c, group)) - amount) <= self.tolerance]
                # Signs can only be guessed when one guess works. Rows near zero fit either way, so ignore them.
                different = {tuple(k for k, g in zip(c, group) if abs(self.amounts[g]) > self.tolerance) for c in fits}
                signs = fits[0] if fits and (fits[0] == minus or len(different) == 1) else None
                if signs:
                    pieces = list(zip(group, signs))
                    break
            if pieces:
                for g, sign in pieces:
                    self.rows[g] = {**self.rows[g], "parent": self.rows[i]["concept"], "weight": float(sign)}
                    waiting.remove(g)
            waiting.append(i)

    def _above(self, i, target):
        while i is not None:
            if i == target:
                return True
            i = self.parent.get(i)
        return False

    def find(self, tags):
        """The first row with one of these tags, trying the tags in order."""
        return next((self.tags.index(t) for t in tags if t in self.tags), None)

    def match(self, pattern, start=0):
        return next((i for i in range(start, len(self.tags)) if re.search(pattern, self.tags[i])), None)

    def beneath(self, i):
        for kid in self.kids[i] + self.loose_kids[i]:
            yield kid
            yield from self.beneath(kid)

    def signed(self, i):
        """[(row, amount toward row i)] and what they leave unexplained. The sign printed on the page and the
        sign in the tree sometimes disagree, so take the reading that adds up."""
        if i not in self._signed:
            self._signed[i] = self._solve(i)
            if self.name == "balance":
                used = {k for k, _ in self._signed[i][0]}
                self.dropped[i] = [k for k in self.kids[i] + self.loose_kids[i] if k not in used]
        return self._signed[i]

    def _solve(self, i):
        total, sure, maybe = self.amounts[i], self.kids[i], self.loose_kids[i]
        if self.name == "balance":  # rows filed under a subtotal they don't fit may belong here
            for k in sure + maybe:
                self.signed(k)
                maybe = maybe + self.dropped.get(k, [])
        weight = lambda k: self.rows[k].get("weight") or 1.0
        printed = lambda k: self.amounts[k]
        by_tree = lambda k: self.amounts[k] * weight(k)
        by_size = lambda k: abs(self.amounts[k]) * weight(k)
        # Costs printed as positives under a profit line, with a tree that forgets to subtract them.
        costs_off = lambda k: self.amounts[k] * (1 if re.search(L.TOTALS["income"], self.tags[k]) else -1)
        money_out = lambda k: -abs(self.amounts[k]) if weight(k) < 0 else self.amounts[k]
        readings = {"cash_flow": (printed, by_tree, money_out), "balance": (by_tree, printed, by_size),
                    "income": (by_tree, printed, by_size, costs_off)}[self.name]
        groups = [sure] if sure else []
        groups += [sure + [m] for m in maybe] + [sure + maybe]
        groups += [sure + [m for m in maybe if m != left] for left in maybe]
        if len(maybe) < 9:
            groups += [sure + list(pair) for pair in combinations(maybe, 2)]
        gap = lambda pairs: total - sum(a for _, a in pairs)
        best = None
        for group in groups:
            for read in readings:
                pairs = [(k, read(k)) for k in group]
                if abs(gap(pairs)) <= self.tolerance:
                    return sorted(pairs), 0.0
                if group and (best is None or abs(gap(pairs)) < abs(gap(best))):
                    best = pairs
        # A detail row printed beside the total that already includes it.
        for group, read in product((sure, sure + maybe) if maybe else (sure,), readings):
            pairs = [(k, read(k)) for k in group]
            big = [p for p in pairs if abs(p[1]) > self.tolerance]
            extra = [k for k, a in big if abs(gap(pairs) + a) <= self.tolerance]
            if extra and len(pairs) > 2 and len({round(self.amounts[k], 1) for k in extra}) == 1:
                self._leave_out(i, extra[-1:])
                return sorted(p for p in pairs if p[0] != extra[-1]), 0.0
            # The same amounts filed twice, for the parent and for its operating partnership or subsidiary.
            once = [p for n, p in enumerate(pairs) if abs(p[1]) <= self.tolerance or p[1] not in [a for _, a in pairs[:n]]]
            if len(once) < len(pairs) and abs(gap(once)) <= self.tolerance:
                return sorted(once), 0.0
            both = [c for c in combinations(big, 2) if abs(gap(pairs) + c[0][1] + c[1][1]) <= self.tolerance]
            if len({tuple(sorted(round(a) for _, a in c)) for c in both}) == 1 and len(big) > 4:
                self._leave_out(i, [k for k, _ in both[0]])
                return sorted(p for p in pairs if p not in both[0]), 0.0
        # Combined filings (a parent and its utilities) sometimes show a subsidiary's amount on the page.
        swaps = [(k, other / MILLION) for k in sure for other in self.rows[k].get("also", {}).get(self.day, [])]
        pairs = [(k, by_tree(k)) for k in sure]
        hits = {(k, a) for k, a in swaps if abs(gap(pairs) + by_tree(k) - a * weight(k)) <= self.tolerance}
        if len(hits) == 1:
            (row, amount), = hits
            self.amounts[row] = amount
            return sorted((k, by_tree(k)) for k in sure), 0.0
        # One or two signs are wrong in the data. Flip them only if a single choice explains the whole gap.
        for group in (sure, sure + maybe):
            for read in readings:
                pairs = [(k, read(k)) for k in group]
                for size in (1, 2):
                    hits = [c for c in combinations([p for p in pairs if abs(p[1]) > self.tolerance], size)
                            if abs(gap(pairs) + 2 * sum(a for _, a in c)) <= self.tolerance]
                    if len(hits) == 1 and (self.name != "balance" or all(
                            re.search("Accumulated|Treasury|Allowance|Deficit", self.tags[k]) for k, _ in hits[0])):
                        wrong = {k for k, _ in hits[0]}
                        for k in wrong:
                            self.rows[k] = {**self.rows[k], "label": f"{self.rows[k]['label']} "
                                                                     "(sign corrected so the section adds up)"}
                        return sorted((k, -a if k in wrong else a) for k, a in pairs), 0.0
        return (sorted(best), gap(best)) if best else ([], 0.0)

    def _leave_out(self, i, rows):
        """Rows that don't belong under total i. A total beside them with no pieces may be made of them."""
        self.dropped[i] = rows
        for j in self.kids[i]:
            if j in rows or self.kids[j] or self.loose_kids[j]:
                continue
            pieces = [k for k in range(j) if k in rows or k in self.loose_kids[i]]
            if len(pieces) > 1 and abs(sum(self.amounts[k] for k in pieces) - self.amounts[j]) <= self.tolerance:
                self._attach(pieces, j)

    def walk(self, i, classify, stop=(), sign=1.0):
        """Yield (line or None, row, amount toward row i). classify(tag) -> (line, whether the tag is exact)."""
        pairs, left = self.signed(i)
        for k, amount in pairs:
            if k in stop:
                yield "stop", k, amount * sign
                continue
            line, exact = classify(self.tags[k], self.label(k).strip())
            below = list(self.beneath(k))
            if line and (any(b in stop for b in below)
                         or not exact and any(classify(self.tags[b])[1] for b in below)):
                line = None  # a more precise line, or a total read on its own, sits inside
            if line or not below:
                yield line, k, amount * sign
            else:
                same = 1.0 if self.amounts[k] == 0 or amount / self.amounts[k] > 0 else -1.0
                yield from self.walk(k, classify, stop, sign * same)
        if abs(left) > self.tolerance:
            yield "unexplained", i, left * sign

    def label(self, i):
        return str(self.rows[i]["label"])

    def value(self, parts, label=None):
        """parts: [(label, amount)]"""
        return Value(sum(a for _, a in parts), label or "; ".join(l for l, _ in parts) or "not filed", self.day,
                     self.filing["accession"], self.filing["url"], list(parts))


def _classifier(exact, loose, labels=()):
    """exact: {line: tags}; loose and labels: [(line, pattern, pattern to exclude or None)]"""
    known = {t: line for line, tags in exact.items() for t in tags}

    def classify(name, label=""):
        if name in known:
            return known[name], True
        for line, pattern, but in loose:
            if re.search(pattern, name) and not (but and re.search(but, name)):
                return line, False
        for line, pattern, but in labels if label else ():
            if re.search(pattern, label, re.I) and not (but and re.search(but, label, re.I)):
                return line, False
        return None, False
    return classify


class _Lines:
    """Collects amounts by line."""

    def __init__(self, s):
        self.s, self.parts = s, defaultdict(list)

    def add(self, line, row, amount, unexplained=False):
        label = f"Difference inside {self.s.label(row)}" if unexplained else self.s.label(row)
        self.parts[line].append((label, amount))

    def total(self, line):
        return sum(a for _, a in self.parts[line]) if line in self.parts else 0.0


# ---------- income statement ----------

def read_income(s):
    out, notes = {}, []
    for line in ("basic_shares", "diluted_shares"):
        i = s.find(L.INCOME[line])
        i = s.match(L.LOOSE_SHARES) if i is None else i
        if i is not None:
            out[line] = s.value([(s.label(i), s.amounts[i])])
    if "diluted_shares" not in out:
        i = s.match(r"^EarningsPerShareDiluted$|PerDilutedShare$|^EarningsPerShareBasicAndDiluted$")
        n = s.find(["NetIncomeLossAvailableToCommonStockholdersBasic", "NetIncomeLoss", "ProfitLoss"])
        if None not in (i, n) and s.amounts[i]:
            shares = s.amounts[n] / (s.amounts[i] * MILLION)
            out["diluted_shares"] = s.value([("Net income / diluted earnings per share", shares)])
    if "diluted_shares" not in out and "basic_shares" in out:
        out["diluted_shares"] = s.value(out["basic_shares"].components, "Basic shares: no diluted count was filed")
    net = s.find(L.INCOME["net_income"])
    net = s.match(L.LOOSE_NET_INCOME) if net is None else net
    if net is None:
        return out, notes
    out["net_income"] = s.value([(s.label(net), s.amounts[net])])
    common = s.find(["NetIncomeLossAvailableToCommonStockholdersBasic"])
    if common is not None:  # after preferred dividends
        out["common_income"] = s.value([(s.label(common), s.amounts[common])])

    interest, other = s.find(["InterestIncomeExpenseNet"]), s.find(["NoninterestIncome"])
    if None not in (interest, other):  # most regional banks don't print a total; replaced below if there is one
        out["revenue"] = s.value([(s.label(i), s.amounts[i]) for i in (interest, other)])

    operating = s.find(L.INCOME["operating_income"])
    if operating is None:
        operating = next((i for i in range(len(s.rows)) if re.search(L.OPERATING_INCOME_LABEL, s.label(i).strip(), re.I)
                          and (s.kids[i] or s.loose_kids[i])), None)
    if operating == net:
        operating = None
    pretax = _find_pretax(s, net, operating)

    # Below pre-tax income: tax, minority interests, discontinued operations.
    after = _Lines(s)
    after_classify = _classifier({"tax": L.INCOME["tax"]}, [("tax", L.LOOSE_TAX, None)])
    outside = []  # rows that belong above pre-tax income, when no pre-tax line was filed
    if s._above(pretax, net) if pretax is not None else False:
        for line, k, amount in s.walk(net, after_classify, stop=(pretax,)):
            if line == "unexplained":
                notes.append(("Net income", amount))
            if line == "stop":
                s.amounts[k] = amount  # the sign that adds up, even if the page has it backwards
            else:
                after.add("tax" if line == "tax" else "after_tax_items", k, amount, line == "unexplained")
    elif pretax is not None:
        i = s.match(L.LOOSE_TAX)
        if i is not None:
            tax = s.amounts[i]
            gap = s.amounts[pretax] - s.amounts[net]
            after.add("tax", i, tax if abs(gap - tax) > abs(gap + tax) + s.tolerance else -tax)
        rest = s.amounts[net] - s.amounts[pretax] - after.total("tax")
        after.parts["after_tax_items"].append(("Items between tax and net income", rest))
    else:
        for line, k, amount in s.walk(net, after_classify, stop=(operating,) if operating is not None else ()):
            if line == "tax":
                after.add("tax", k, amount, line == "unexplained")
            elif line != "stop" and re.search(L.AFTER_TAX, s.tags[k]):
                after.add("after_tax_items", k, amount, line == "unexplained")
            elif line != "stop":
                outside.append((k, amount))
    out["tax"] = s.value([(l, -a) for l, a in after.parts["tax"]], None if after.parts["tax"] else "No tax line filed")
    out["after_tax_items"] = s.value(after.parts["after_tax_items"])
    if pretax is not None:
        out["pretax_income"] = s.value([(s.label(pretax), s.amounts[pretax])])
    else:
        out["pretax_income"] = s.value(
            [("Net income", s.amounts[net]), ("Tax", out["tax"].amount),
             ("less items below tax", -out["after_tax_items"].amount)], "Worked out: net income plus tax")
    earned = out["pretax_income"].amount

    # Between operating and pre-tax income: interest and one-offs.
    classify = _classifier({k: v for k, v in L.INCOME.items() if k in ("revenue", "cost_of_sales", "rnd", "sga")},
                           L.LOOSE_INCOME)
    if operating is not None:
        between = _Lines(s)
        if pretax is not None and pretax != operating and s._above(operating, pretax):
            interest = _classifier({}, [("net_interest", L.INTEREST, None)])
            for line, k, amount in s.walk(pretax, interest, stop=(operating,)):
                if line == "unexplained":
                    notes.append(("Pre-tax income", amount))
                if line == "stop":
                    s.amounts[k] = amount
                else:
                    between.add("net_interest" if line == "net_interest" else "other_nonoperating", k, amount, line == "unexplained")
        elif outside:
            for k, amount in outside:
                between.add("net_interest" if re.search(L.INTEREST, s.tags[k]) else "other_nonoperating", k, amount)
        out["net_interest"] = s.value(between.parts["net_interest"])
        rest = earned - s.amounts[operating] - between.total("net_interest") - between.total("other_nonoperating")
        if abs(rest) > s.tolerance:
            between.parts["other_nonoperating"].append(("Other items above pre-tax income", rest))
        out["other_nonoperating"] = s.value(between.parts["other_nonoperating"])
        out["operating_income"] = s.value([(s.label(operating), s.amounts[operating])])
        rows = list(s.walk(operating, classify))
    else:
        rows = list(s.walk(pretax, classify)) if pretax is not None else [(*classify(s.tags[k])[:1], k, a) for k, a in outside]
        paid = [(k, a) for line, k, a in rows if line != "unexplained" and re.search(L.INTEREST_EXPENSE, s.tags[k])]
        rows = [(line, k, a) for line, k, a in rows if (k, a) not in paid]
        interest = [(s.label(k), a) for k, a in paid]
        if not interest:  # shown only inside another line
            k = s.match(L.INTEREST_EXPENSE)
            interest = [(s.label(k), -abs(s.amounts[k]))] if k is not None else []
        out["net_interest"] = s.value(interest)
        out["other_nonoperating"] = s.value([], "Inside operating income")
        out["operating_income"] = s.value(
            [("Pre-tax income", earned), *[(l, -a) for l, a in interest]],
            "Worked out: pre-tax income before interest expense, because no operating income line was filed")
    _operating_lines(s, out, rows, notes)
    return out, notes


def _find_pretax(s, net, operating):
    """The line beside tax that holds the rest of the business. Its tag varies more than its place."""
    tax = s.match(L.LOOSE_TAX)
    if tax is not None and tax in s.parent:
        up = s.parent[tax]
        beside = [k for k in s.kids[up] + s.loose_kids[up] if k != tax and not re.search(L.LOOSE_TAX, s.tags[k])]
        for k in beside:
            if operating is not None and s._above(operating, k) and (k != operating or len(beside) < 2):
                return k
        for k in beside:
            if any(re.search(L.LOOSE_INCOME[0][1], s.tags[b]) or s.tags[b] in L.INCOME["revenue"] for b in s.beneath(k)):
                return k
    i = s.find(L.INCOME["pretax_income"])
    return s.match(L.LOOSE_PRETAX) if i is None else i


def _operating_lines(s, out, rows, notes):
    """Revenue and costs down to operating income. The remainder goes in other operating costs."""
    got = _Lines(s)
    for line, k, amount in rows:
        if line == "unexplained":
            notes.append(("Operating income", amount))
        got.add(line if line in ("revenue", "cost_of_sales", "rnd", "sga") else "other_operating", k, amount, line == "unexplained")
    for line, k, amount in rows:  # write-downs printed inside a cost total
        if line in ("cost_of_sales", "sga"):
            for b in s.beneath(k):
                if re.search(L.ONE_OFF, s.tags[b]) and not s.kids[b] and s.amounts[b] > 0 > amount:
                    got.parts[line].append((f"less {s.label(b)}", s.amounts[b]))
                    got.add("other_operating", b, -s.amounts[b])
    one_off = {s.label(k) for _, k, _ in rows if re.search(L.ONE_OFF, s.tags[k])}
    if got.total("revenue") <= 0:
        got.parts.pop("revenue", None)
        i = s.find(L.INCOME["revenue"])
        if i is None:
            i = s.match(L.LOOSE_INCOME[0][1])
        if i is None:
            i = next((i for i in range(len(s.rows)) if re.search(L.REVENUE_LABEL, s.label(i).strip(), re.I)), None)
        if i is None:
            return
        got.add("revenue", i, s.amounts[i])
        used = {k for line, k, _ in rows}
        for line in ("cost_of_sales", "rnd", "sga"):  # printed, but outside the tree
            j = s.find(L.INCOME[line])
            j = s.match(L.SPLIT_SGA) if j is None and line == "sga" else j
            if j is not None and j not in used and not got.parts[line]:
                got.add(line, j, -abs(s.amounts[j]))
        got.parts["other_operating"] = []
    if any(line == "unexplained" for line, *_ in rows):  # signs can't be trusted: costs are costs
        used = {k for _, k, _ in rows}
        for line in ("cost_of_sales", "rnd", "sga"):
            got.parts[line] = [(l, a if l.startswith("less ") else -abs(a)) for l, a in got.parts[line]]
            j = s.find(L.INCOME[line])
            j = s.match(L.SPLIT_SGA) if j is None and line == "sga" else j
            if j is not None and j not in used and not got.parts[line]:
                got.add(line, j, -abs(s.amounts[j]))
        listed = sum(got.total(line) for line in ("revenue", "cost_of_sales", "rnd", "sga"))
        listed += sum(a for line, _, a in rows if line not in ("revenue", "cost_of_sales", "rnd", "sga", "unexplained"))
        notes[:] = [n for n in notes if n[0] != "Operating income"]
        if abs(out["operating_income"].amount - listed) > s.tolerance:
            notes.append(("Operating income", out["operating_income"].amount - listed))
    out["revenue"] = s.value(got.parts["revenue"])
    for line in ("cost_of_sales", "rnd", "sga"):
        if got.parts[line]:
            out[line] = s.value([(l, -a) for l, a in got.parts[line]])
    left = (out["revenue"].amount - out["operating_income"].amount
            - sum(out[line].amount for line in ("cost_of_sales", "rnd", "sga") if line in out))
    others = [(l, -a) for l, a in got.parts["other_operating"]]
    if abs(left - sum(a for _, a in others)) > s.tolerance:
        others = [("Every other cost and gain above operating income", left)]
    if "cost_of_sales" in out:
        out["other_operating"] = s.value(others)
    else:
        rare = [(l, a) for l, a in others if l in one_off]
        out["cost_of_sales"] = s.value([(l, a) for l, a in others if l not in one_off],
                                       "All operating costs: the company doesn't report cost of sales on its own")
        out["other_operating"] = s.value(rare, None if rare else "Inside cost of sales")


# ---------- balance sheet ----------

CURRENT_ASSETS = ("cash", "short_term_investments", "receivables", "inventory", "held_for_sale_assets")
FIXED_ASSETS = ("long_term_investments", "ppe", "goodwill", "intangibles")


def read_balance(s):
    out, notes = {}, []
    assets, bottom = s.find(["Assets"]), s.match(r"^LiabilitiesAndStockholdersEquity|^LiabilitiesAndPartners|^LiabilitiesAndEquity")
    if assets is None:
        return out, notes
    out["total_assets"] = s.value([(s.label(assets), s.amounts[assets])])
    current = s.find(["AssetsCurrent"])

    short, long = _Lines(s), _Lines(s)
    any_asset = _classifier({k: v for k, v in L.BALANCE.items() if k in CURRENT_ASSETS + FIXED_ASSETS},
                            L.LOOSE_ASSETS, L.LABELS_ASSETS)

    def keep_only(lines):
        def classify(name, label=""):
            line, exact = any_asset(name, label)
            if line == "short_term_investments" and line not in lines:
                line = "long_term_investments"  # the same securities, held outside current assets
            return (line, exact) if line in lines else (None, False)
        return classify

    if current is not None:
        for line, k, amount in s.walk(current, keep_only(CURRENT_ASSETS)):
            if line == "unexplained":
                notes.append(("Current assets", amount))
            short.add(line if line in CURRENT_ASSETS else "other_current_assets", k, amount, line == "unexplained")
        out["total_current_assets"] = s.value([(s.label(current), s.amounts[current])])
        if not short.parts["cash"]:  # filed only as cash including restricted cash
            other = short.parts["other_current_assets"]
            short.parts["cash"] = [p for p in other if re.search(r"^(total )?cash", p[0].strip(), re.I)]
            short.parts["other_current_assets"] = [p for p in other if p not in short.parts["cash"]]
    wanted = FIXED_ASSETS if current is not None else CURRENT_ASSETS + FIXED_ASSETS
    for line, k, amount in s.walk(assets, keep_only(wanted), stop=(current,)):
        if line == "unexplained":
            notes.append(("Total assets", amount))
        if line != "stop":
            (short if line in CURRENT_ASSETS else long).add(
                line if line in wanted else "other_noncurrent_assets", k, amount, line == "unexplained")
    if current is None:
        # Utilities, REITs, banks and some others don't split current from long-term.
        out["total_current_assets"] = s.value([(l, a) for line in CURRENT_ASSETS for l, a in short.parts[line]],
                                              "Worked out: no current / long-term split was filed")
        short.parts["other_current_assets"] = []
    for group, names in ((short, (*CURRENT_ASSETS, "other_current_assets")),
                         (long, (*FIXED_ASSETS, "other_noncurrent_assets"))):
        out |= {line: s.value(group.parts[line]) for line in names}

    if bottom is not None:
        _liabilities(s, out, notes, assets, bottom)
    return out, notes


def _liabilities(s, out, notes, assets, bottom):
    current = s.find(["LiabilitiesCurrent"])
    exact = {"payables": L.BALANCE["payables"], "held_for_sale_liabilities": L.BALANCE["held_for_sale_liabilities"]}
    classify = _classifier(exact, L.LOOSE_LIABILITIES, L.LABELS_LIABILITIES)
    short, long, owners = _Lines(s), _Lines(s), _Lines(s)
    if current is not None:
        for line, k, amount in s.walk(current, classify):
            if line == "unexplained":
                notes.append(("Current liabilities", amount))
            line = "short_term_debt" if line == "debt" else line
            short.add(line if line in ("payables", "short_term_debt", "held_for_sale_liabilities")
                      else "other_current_liabilities", k, amount, line == "unexplained")
        out["total_current_liabilities"] = s.value([(s.label(current), s.amounts[current])])

    plain = s.find(["StockholdersEquity"])
    equity = plain
    if equity is None:
        equity = s.find(L.BALANCE["equity"])
        equity = s.match(L.LOOSE_EQUITY) if equity is None else equity
    if equity is None:
        return
    # Walk everything beneath the bottom line, treating the owners' share separately.
    everyone = s.find(["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"])
    inside_equity = set(s.beneath(equity)) | {equity}
    if plain is not None and everyone is not None:
        inside_equity |= set(s.beneath(everyone)) | {everyone}
    for line, k, amount in s.walk(bottom, classify, stop=(current, equity)):
        # Anything unexplained shows up when the total is checked against assets less equity.
        if line in ("stop", "unexplained") or k in inside_equity:
            continue
        if line == "minority":
            owners.add("minority_interest", k, amount, line == "unexplained")
        elif line == "debt":
            long.add("long_term_debt", k, amount, line == "unexplained")
        elif line == "payables" and current is None:
            short.add("payables", k, amount, line == "unexplained")
        elif re.search(L.EQUITY_PIECE, s.tags[k]) and not s.kids[k]:
            owners.add("loose_equity", k, amount, line == "unexplained")
        else:
            long.add("other_noncurrent_liabilities", k, amount, line == "unexplained")
    if plain is not None and everyone is not None:
        share = s.amounts[everyone] - s.amounts[plain]
        if share < -.02 * abs(s.amounts[plain]) and not any(re.search(L.MINORITY, t) for t in s.tags):
            equity = everyone  # the smaller figure on the page belongs to a subsidiary or another year
        else:
            under = {s.label(k) for k in s.beneath(everyone)}
            rest = [p for p in owners.parts["minority_interest"] if p[0] not in under]
            owners.parts["minority_interest"] = rest + [("Noncontrolling interests: total equity less the company's own", share)]
    held = s.amounts[equity]
    parts = [(s.label(equity), held)]
    for k in s.beneath(equity):
        name, amount = s.tags[k], s.amounts[k]
        if re.search(L.PREFERRED, name) or (plain is None and re.search(L.MINORITY, name)):
            if amount and not any(re.search(L.PREFERRED + "|" + L.MINORITY, s.tags[b]) for b in s.beneath(k)):
                owners.add("minority_interest", k, amount, line == "unexplained")
                parts.append((f"less {s.label(k)}", -amount))
    out["equity"] = s.value(parts)
    out["minority_interest"] = s.value(owners.parts["minority_interest"])
    out["total_liabilities"] = s.value(
        [("Total assets", s.amounts[assets]), ("less equity", -out["equity"].amount),
         ("less minority interests and preferred stock", -out["minority_interest"].amount)],
        "Total assets less equity, minority interests and preferred stock")
    if current is None:
        out["total_current_liabilities"] = s.value(short.parts["payables"],
                                                   "Worked out: no current / long-term split was filed")
        short.parts["other_current_liabilities"] = []
    out |= {line: s.value(short.parts[line]) for line in
            ("payables", "short_term_debt", "held_for_sale_liabilities", "other_current_liabilities")}
    out |= {line: s.value(long.parts[line]) for line in ("long_term_debt", "other_noncurrent_liabilities")}


# ---------- cash flow ----------

def read_cash_flow(s):
    out, notes = {}, []
    sections = (
        ("operating_cash_flow", "Operating cash flow", "other_operating_cash", ("stock_comp",), L.LOOSE_OPERATING_CASH),
        ("investing_cash_flow", "Investing cash flow", "other_investing_cash", ("acquisitions",), L.LOOSE_INVESTING),
        ("financing_cash_flow", "Financing cash flow", "other_financing_cash",
         ("stock_issued", "buybacks", "dividends"), L.LOOSE_FINANCING))
    for total, title, other, exact, loose in sections:
        i = s.find(L.CASH_FLOW[total])
        i = s.match(L.LOOSE_CASH_TOTAL[total]) if i is None else i
        if i is None:
            continue
        out[total] = s.value([(s.label(i), s.amounts[i])])
        got = _Lines(s)
        for line, k, amount in s.walk(i, _classifier({e: L.CASH_FLOW[e] for e in exact}, loose)):
            if line == "unexplained":
                notes.append((title, amount))
            got.add(line if line and line != "unexplained" else other, k, amount, line == "unexplained")
        if total == "operating_cash_flow" and not got.parts["start"] and not got.parts["da"]:
            _reconciliation(s, i, got, loose)
        if total == "operating_cash_flow" and got.parts["start"]:
            out["cash_flow_start"] = s.value(got.parts.pop("start"))
        lines = {line for line, *_ in loose} | set(exact) | {other}
        out |= {line: s.value(got.parts[line]) for line in lines - {"start"}}
    i = s.match(r"PeriodIncreaseDecrease")
    if i is not None:
        out["change_in_cash"] = s.value([(s.label(i), s.amounts[i])])
    fx = s.match(r"^EffectOfExchangeRate")
    if fx is not None:
        out["fx_on_cash"] = s.value([(s.label(fx), s.amounts[fx])])
        if i is not None and "PeriodIncreaseDecreaseExcluding" in s.tags[i]:  # printed before FX, so add it
            out["change_in_cash"] = s.value([(s.label(i), s.amounts[i]), (s.label(fx), s.amounts[fx])])
    return out, notes


def _reconciliation(s, total, got, loose):
    """Companies that report cash received and paid directly show net income to cash flow separately, below."""
    classify = _classifier({"stock_comp": L.CASH_FLOW["stock_comp"]}, loose)
    found = [(classify(s.tags[k])[0], k) for k in range(len(s.rows)) if not s._above(k, total)]
    found = [(line, k) for line, k in found if line and k not in s.kids[total] and k not in s.loose_kids[total]]
    if not any(line == "da" for line, _ in found) or not any(line == "start" for line, _ in found):
        return
    got.parts.clear()
    for line, k in found:
        got.add(line, k, s.amounts[k])
    rest = s.amounts[total] - sum(got.total(line) for line in list(got.parts))
    got.parts["other_operating_cash"].append(("Everything else between net income and operating cash flow", rest))


READERS = {"income": read_income, "balance": read_balance, "cash_flow": read_cash_flow}
