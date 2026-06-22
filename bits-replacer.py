#!/usr/bin/env python3
"""Replace `#include <bits/stdc++.h>` with the minimal real headers a file needs.

Heuristic, dependency-free. It strips comments/strings, scans the remaining code
for known standard-library symbols, maps them to headers, and swaps the
bits/stdc++.h line for the sorted set of headers actually used.

Usage:
    bits-replacer.py sol.cpp                # preview a diff, file untouched
    bits-replacer.py sol.cpp --stdout       # print the transformed file
    bits-replacer.py sol.cpp --apply        # rewrite in place (.bak backup)
    bits-replacer.py sol.cpp --apply --no-backup
    bits-replacer.py sol.cpp --verify       # compile-check the result (-fsyntax-only)
    bits-replacer.py sol.cpp --full         # don't minimise: inline all std headers

Heuristics are conservative: when a symbol could come from more than one header,
it includes all candidates. False positives only add an unused header (harmless);
the dangerous case is a missed header, so `--verify` is recommended before trusting
the output for a non-GCC compiler.
"""
from __future__ import annotations

import argparse
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile

# header -> identifiers that imply it. An identifier may appear under several
# headers; all matching headers are emitted (over-include rather than miss).
HEADER_SYMBOLS: dict[str, tuple[str, ...]] = {
    "iostream": ("cin", "cout", "cerr", "clog", "endl", "ends", "flush",
                 "istream", "ostream", "iostream", "ios", "ios_base", "streamsize"),
    "iomanip": ("setprecision", "setw", "setfill", "setbase", "fixed",
                "scientific", "hexfloat", "defaultfloat", "boolalpha", "noboolalpha"),
    "sstream": ("stringstream", "istringstream", "ostringstream", "stringbuf"),
    "fstream": ("ifstream", "ofstream", "fstream", "filebuf"),
    "string": ("string", "to_string", "stoi", "stol", "stoll", "stod", "stof",
               "stold", "stoul", "stoull", "getline", "basic_string", "char_traits",
               "string_view"),
    "vector": ("vector",),
    "map": ("map", "multimap"),
    "unordered_map": ("unordered_map", "unordered_multimap"),
    "set": ("set", "multiset"),
    "unordered_set": ("unordered_set", "unordered_multiset"),
    "array": ("array",),
    "deque": ("deque",),
    "queue": ("queue", "priority_queue"),
    "stack": ("stack",),
    "list": ("list",),
    "forward_list": ("forward_list",),
    "bitset": ("bitset",),
    "utility": ("pair", "make_pair", "move", "forward", "exchange", "swap"),
    "tuple": ("tuple", "make_tuple", "tie", "tuple_cat", "get", "ignore"),
    "algorithm": ("sort", "stable_sort", "partial_sort", "max", "min", "minmax",
                  "max_element", "min_element", "minmax_element", "lower_bound",
                  "upper_bound", "binary_search", "equal_range", "reverse", "unique",
                  "next_permutation", "prev_permutation", "count", "count_if",
                  "find", "find_if", "find_if_not", "fill", "fill_n", "copy",
                  "copy_if", "copy_n", "transform", "for_each", "remove", "remove_if",
                  "partition", "stable_partition", "nth_element", "merge",
                  "set_union", "set_intersection", "set_difference", "clamp",
                  "all_of", "any_of", "none_of", "rotate", "shuffle", "random_shuffle",
                  "swap_ranges", "includes", "generate", "generate_n", "lexicographical_compare",
                  "is_sorted", "make_heap", "push_heap", "pop_heap", "sort_heap"),
    "numeric": ("accumulate", "partial_sum", "inner_product", "iota", "gcd", "lcm",
                "adjacent_difference", "reduce", "exclusive_scan", "inclusive_scan",
                "midpoint"),
    "cmath": ("sqrt", "cbrt", "pow", "fabs", "ceil", "floor", "round", "trunc",
              "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh",
              "tanh", "log", "log2", "log10", "exp", "exp2", "hypot", "fmod",
              "isnan", "isinf", "isfinite", "signbit", "copysign", "nan",
              "INFINITY", "NAN", "M_PI"),
    "cstdlib": ("abs", "labs", "llabs", "atoi", "atol", "atoll", "strtol", "strtoll",
                "strtod", "rand", "srand", "qsort", "bsearch", "exit", "abort",
                "getenv", "system", "div", "ldiv"),
    "cstdio": ("printf", "scanf", "sprintf", "snprintf", "sscanf", "fprintf",
               "fscanf", "fopen", "fclose", "fgets", "fputs", "fread", "fwrite",
               "putchar", "getchar", "puts", "perror", "freopen", "EOF", "FILE",
               "stdin", "stdout", "stderr", "getline"),
    "cstring": ("memset", "memcpy", "memmove", "memcmp", "memchr", "strlen",
                "strcmp", "strncmp", "strcpy", "strncpy", "strcat", "strncat",
                "strchr", "strrchr", "strstr", "strtok"),
    "cctype": ("isdigit", "isalpha", "isalnum", "isspace", "isupper", "islower",
               "isxdigit", "ispunct", "isprint", "iscntrl", "toupper", "tolower"),
    "climits": ("INT_MAX", "INT_MIN", "LLONG_MAX", "LLONG_MIN", "LONG_MAX",
                "LONG_MIN", "UINT_MAX", "ULLONG_MAX", "ULONG_MAX", "SHRT_MAX",
                "SHRT_MIN", "CHAR_BIT", "CHAR_MAX", "CHAR_MIN"),
    "cfloat": ("DBL_MAX", "DBL_MIN", "DBL_EPSILON", "FLT_MAX", "FLT_MIN",
               "FLT_EPSILON", "LDBL_MAX"),
    "limits": ("numeric_limits",),
    "cstdint": ("int8_t", "uint8_t", "int16_t", "uint16_t", "int32_t", "uint32_t",
                "int64_t", "uint64_t", "intmax_t", "uintmax_t", "intptr_t",
                "uintptr_t", "INT64_MAX", "INT32_MAX", "UINT64_MAX"),
    "cassert": ("assert",),
    "ctime": ("clock", "clock_t", "time_t", "CLOCKS_PER_SEC", "difftime", "strftime"),
    "chrono": ("chrono",),
    "random": ("mt19937", "mt19937_64", "random_device", "default_random_engine",
               "uniform_int_distribution", "uniform_real_distribution",
               "normal_distribution", "bernoulli_distribution", "minstd_rand"),
    "functional": ("function", "greater", "less", "hash", "bind", "plus", "minus",
                   "multiplies", "divides", "modulus", "negate", "ref", "cref",
                   "bit_and", "bit_or", "bit_xor", "logical_and", "logical_or"),
    "iterator": ("back_inserter", "front_inserter", "inserter", "istream_iterator",
                 "ostream_iterator", "istreambuf_iterator", "ostreambuf_iterator",
                 "advance", "next", "prev", "distance", "make_move_iterator",
                 "begin", "end", "rbegin", "rend"),
    "memory": ("shared_ptr", "unique_ptr", "weak_ptr", "make_shared", "make_unique",
               "allocator", "addressof"),
    "complex": ("complex", "polar", "conj", "norm", "arg"),
    "type_traits": ("is_same", "enable_if", "is_integral", "is_floating_point",
                    "decay", "conditional", "remove_reference", "is_arithmetic",
                    "is_signed", "is_unsigned"),
    "stdexcept": ("runtime_error", "logic_error", "invalid_argument", "out_of_range",
                  "length_error", "overflow_error", "domain_error", "range_error"),
    "initializer_list": ("initializer_list",),
    "optional": ("optional", "nullopt"),
    "variant": ("variant", "holds_alternative", "get_if"),
    "regex": ("regex", "smatch", "cmatch", "regex_match", "regex_search",
              "regex_replace", "sregex_iterator"),
    "valarray": ("valarray",),
}

# When namespace-qualified usage matters, key off the namespace token too.
NAMESPACE_HEADERS: dict[str, str] = {
    "chrono": "chrono",
    "this_thread": "thread",
    "filesystem": "filesystem",
}

# Symbols that signal GCC-only extensions bits/stdc++.h does NOT actually cover;
# a minimal replacement cannot reproduce them on a non-GCC compiler.
GCC_ONLY_HINTS: dict[str, str] = {
    "__gnu_pbds": "ext/pb_ds policy containers (tree, gp_hash_table) - GCC only",
    "gp_hash_table": "ext/pb_ds gp_hash_table - GCC only",
    "cc_hash_table": "ext/pb_ds cc_hash_table - GCC only",
    "__int128": "__int128 is a GCC/Clang type extension (no header, GCC/Clang only)",
    "__builtin_popcount": "__builtin_* are compiler intrinsics (no header)",
    "__builtin_clz": "__builtin_* are compiler intrinsics (no header)",
    "__builtin_ctz": "__builtin_* are compiler intrinsics (no header)",
    "__gcd": "std::__gcd is a libstdc++ internal; prefer std::gcd from <numeric>",
}

# Full expansion (portable replacement) for --full. Mirrors common libstdc++ stdc++.h.
FULL_HEADERS = [
    "algorithm", "array", "bitset", "cassert", "cctype", "cfloat", "climits",
    "cmath", "complex", "cstdint", "cstdio", "cstdlib", "cstring", "ctime",
    "deque", "fstream", "functional", "iomanip", "iostream", "iterator",
    "limits", "list", "map", "memory", "numeric", "queue", "random", "set",
    "sstream", "stack", "string", "tuple", "unordered_map", "unordered_set",
    "utility", "valarray", "vector",
]

# A stable, roughly canonical ordering for emitted includes (C then C++ containers
# then algorithms then I/O), falling back to alphabetical for anything unlisted.
ORDER = [
    "cassert", "cctype", "cfloat", "climits", "cmath", "cstdint", "cstdio",
    "cstdlib", "cstring", "ctime",
    "array", "bitset", "deque", "forward_list", "list", "map", "queue", "set",
    "stack", "unordered_map", "unordered_set", "vector",
    "complex", "valarray",
    "algorithm", "functional", "iterator", "memory", "numeric", "tuple",
    "utility", "limits", "type_traits", "initializer_list", "optional", "variant",
    "random", "chrono", "thread", "regex", "stdexcept",
    "string", "string_view",
    "iostream", "iomanip", "sstream", "fstream",
]

BITS_RE = re.compile(r'^([ \t]*)#\s*include\s*[<"]\s*bits/stdc\+\+\.h\s*[>"].*$',
                     re.MULTILINE)
IDENT_RE = re.compile(r'[A-Za-z_]\w*')


def strip_code(src: str) -> str:
    """Remove comments, string and char literals so identifier scanning is clean."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        two = src[i:i + 2]
        if two == "//":
            j = src.find("\n", i)
            i = n if j == -1 else j
        elif two == "/*":
            j = src.find("*/", i + 2)
            i = n if j == -1 else j + 2
        elif c == '"':
            # raw string R"delim( ... )delim"
            if i >= 1 and src[i - 1] == 'R':
                m = re.match(r'"([^(]*)\(', src[i:])
                if m:
                    delim = ")" + m.group(1) + '"'
                    j = src.find(delim, i)
                    i = n if j == -1 else j + len(delim)
                    continue
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == '"':
                    i += 1
                    break
                i += 1
        elif c == "'":
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == "'":
                    i += 1
                    break
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def needed_headers(src: str) -> tuple[list[str], list[str]]:
    """Return (sorted headers to include, warnings about GCC-only usage)."""
    code = strip_code(src)
    tokens = set(IDENT_RE.findall(code))

    symbol_to_headers: dict[str, list[str]] = {}
    for header, syms in HEADER_SYMBOLS.items():
        for s in syms:
            symbol_to_headers.setdefault(s, []).append(header)

    found: set[str] = set()
    for tok in tokens:
        if tok in symbol_to_headers:
            found.update(symbol_to_headers[tok])
        if tok in NAMESPACE_HEADERS:
            found.add(NAMESPACE_HEADERS[tok])

    warnings = [f"{tok}: {GCC_ONLY_HINTS[tok]}" for tok in sorted(tokens)
                if tok in GCC_ONLY_HINTS]

    order_index = {h: i for i, h in enumerate(ORDER)}
    headers = sorted(found, key=lambda h: (order_index.get(h, len(ORDER)), h))
    return headers, warnings


def build_replacement(headers: list[str], indent: str) -> str:
    if not headers:
        # Nothing detected; keep a single safe catch-all so the file still builds.
        return f"{indent}#include <iostream>"
    return "\n".join(f"{indent}#include <{h}>" for h in headers)


def transform(src: str, full: bool) -> tuple[str, list[str], list[str]]:
    """Return (new_src, headers_used, warnings)."""
    matches = list(BITS_RE.finditer(src))
    if not matches:
        return src, [], []

    if full:
        headers, warnings = FULL_HEADERS, []
    else:
        headers, warnings = needed_headers(src)

    # Replace each bits line, preserving its indentation. Only the first match
    # gets the full header block; any duplicates are dropped.
    first_done = [False]

    def inner(m: re.Match) -> str:
        if first_done[0]:
            return ""  # drop duplicate bits includes
        first_done[0] = True
        return build_replacement(headers, m.group(1))

    new_src = BITS_RE.sub(inner, src)
    return new_src, headers, warnings


def process_file(path: str, args) -> int:
    try:
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        print(f"error: cannot read {path}: {e}", file=sys.stderr)
        return 1

    if not BITS_RE.search(src):
        print(f"{path}: no bits/stdc++.h include found, skipping", file=sys.stderr)
        return 0

    new_src, headers, warnings = transform(src, args.full)

    # Status/progress messages go to stderr so stdout carries only the product
    # (the diff or, under --stdout, the transformed source) and can be redirected.
    label = "all std headers (--full)" if args.full else f"{len(headers)} headers"
    print(f"{path}: {label}: {' '.join(headers)}", file=sys.stderr)
    for w in warnings:
        print(f"  warning: {w}", file=sys.stderr)

    if args.verify:
        ok, msg = verify_compiles(new_src, path)
        status = "OK" if ok else "FAILED"
        print(f"  verify ({status}): {msg}", file=sys.stderr)
        if not ok and not args.apply:
            return 2

    if args.stdout:
        sys.stdout.write(new_src)
        return 0

    if args.apply:
        if not args.no_backup:
            shutil.copy2(path, path + ".bak")
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_src)
        backup = "" if args.no_backup else f" (backup at {path}.bak)"
        print(f"  applied{backup}", file=sys.stderr)
    else:
        diff = difflib.unified_diff(
            src.splitlines(keepends=True), new_src.splitlines(keepends=True),
            fromfile=path, tofile=path + " (proposed)")
        sys.stdout.writelines(diff)
    return 0


def verify_compiles(new_src: str, original_path: str) -> tuple[bool, str]:
    compiler = shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        return False, "no g++/clang++ found on PATH"
    ext = os.path.splitext(original_path)[1] or ".cpp"
    with tempfile.NamedTemporaryFile("w", suffix=ext, delete=False) as tf:
        tf.write(new_src)
        tmp = tf.name
    try:
        proc = subprocess.run(
            [compiler, "-std=c++17", "-fsyntax-only", tmp],
            capture_output=True, text=True)
    finally:
        os.unlink(tmp)
    if proc.returncode == 0:
        return True, f"{os.path.basename(compiler)} -fsyntax-only passed"
    first = proc.stderr.strip().splitlines()
    return False, (first[0] if first else "compile failed")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", help="C++ source files")
    p.add_argument("--apply", "-i", action="store_true",
                   help="rewrite files in place (default: preview diff)")
    p.add_argument("--no-backup", action="store_true",
                   help="with --apply, do not write a .bak backup")
    p.add_argument("--stdout", action="store_true",
                   help="print transformed file to stdout instead of a diff")
    p.add_argument("--verify", action="store_true",
                   help="compile-check the result with -fsyntax-only")
    p.add_argument("--full", action="store_true",
                   help="inline all std headers instead of minimising")
    args = p.parse_args(argv)

    rc = 0
    for path in args.files:
        rc = process_file(path, args) or rc
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
