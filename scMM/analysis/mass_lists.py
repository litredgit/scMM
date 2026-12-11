"""Mass-list expression matching adapted from SCMM-GUI 0.4.0."""

import re
from collections import deque

import numpy as np


def parse_mass_expression(expression, ports):
    """Parse AND / OR / EXCEPT over stable input ports."""
    aliases = set(ports)
    tokens = deque(re.findall(r"[A-Z][A-Z0-9]*|[^\s]", expression.upper()))

    def operand():
        token = tokens.popleft() if tokens else ""
        if token == "(":
            value = parse_or()
            if not tokens or tokens.popleft() != ")":
                raise ValueError("m/z 表达式括号未闭合。")
            return value
        if token not in aliases:
            raise ValueError(f"无法识别 m/z 清单输入 {token or 'EOF'}。")
        return token

    def combine(operators, read):
        value = read()
        while tokens and tokens[0] in operators:
            operation = tokens.popleft()
            right = read()
            if operation in {"AND", "OR"} and isinstance(value, tuple) and value[0] == operation:
                value = (*value, right)
            else:
                value = (operation, value, right)
        return value

    def parse_and():
        return combine({"AND", "EXCEPT"}, operand)

    def parse_or():
        return combine({"OR"}, parse_and)

    try:
        tree = parse_or()
    except RecursionError as exc:
        raise ValueError("m/z 表达式嵌套过深。") from exc
    if tokens or len(mass_expression_inputs(tree)) < 2:
        raise ValueError("请用 AND、OR 或 EXCEPT 连接至少两个不同的清单。")
    return tree


def mass_expression_inputs(tree, *, included_only=False):
    if isinstance(tree, str):
        return {tree}
    operation, *operands = tree
    if included_only and operation == "EXCEPT":
        operands = operands[:1]
    return set().union(
        *(mass_expression_inputs(child, included_only=included_only) for child in operands)
    )


def evaluate_mass_expression(tree, axes, ppm):
    """Return original-mass groups and the number removed by EXCEPT operations."""
    if not np.isfinite(ppm) or ppm < 0:
        raise ValueError("ppm 容差须为非负有限数值。")
    fraction = ppm * 1e-6
    excluded = 0

    def joined(groups):
        members = sorted(set(item for group in groups for item in group))
        low, high = members[0][0], members[-1][0]
        if high - low <= low * fraction and len({port for _, port in members}) == len(members):
            return members
        return None

    def evaluate(node):
        nonlocal excluded
        if isinstance(node, str):
            return [[(mass, node)] for mass in np.unique(axes[node])]
        operation, *parts = node
        operands = [evaluate(part) for part in parts]
        if operation == "EXCEPT":
            left, right = operands
            blacklist = np.unique([mass for group in right for mass, _ in group])
            if not len(blacklist) or not left:
                return left
            masses = np.array([mass for group in left for mass, _ in group])
            at = blacklist.searchsorted(masses)
            lower = blacklist[np.maximum(at - 1, 0)]
            upper = blacklist[np.minimum(at, len(blacklist) - 1)]
            hits = np.abs(masses - lower) <= np.minimum(masses, lower) * fraction
            hits |= np.abs(masses - upper) <= np.minimum(masses, upper) * fraction
            starts = np.cumsum([0, *(len(group) for group in left[:-1])])
            kept = [
                group
                for group, hit in zip(left, np.logical_or.reduceat(hits, starts), strict=True)
                if not hit
            ]
            excluded += len(left) - len(kept)
            return kept
        if operation == "AND":
            heads = [0] * len(operands)
            output = []
            while all(head < len(axis) for head, axis in zip(heads, operands, strict=True)):
                groups = [axis[head] for axis, head in zip(operands, heads, strict=True)]
                if (group := joined(groups)) is not None:
                    output.append(group)
                    heads = [head + 1 for head in heads]
                else:
                    heads[min(range(len(groups)), key=lambda index: groups[index][0][0])] += 1
            return output
        entries = sorted(
            (group[0][0], index, group) for index, axis in enumerate(operands) for group in axis
        )
        output, used = [], []
        first = 0
        for mass, index, group in entries:
            while (
                first < len(output) and mass - output[first][0][0] > output[first][0][0] * fraction
            ):
                first += 1
            options = []
            for i in range(first, len(output)):
                if index not in used[i] and (merged := joined((output[i], group))) is not None:
                    options.append((max(0.0, mass - output[i][-1][0]), i, merged))
            if options:
                _, chosen, output_group = min(options)
                output[chosen] = output_group
                used[chosen].add(index)
            else:
                output.append(group)
                used.append({index})
        return output

    return evaluate(tree), excluded
