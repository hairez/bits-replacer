# bits-replacer

Replace `#include <bits/stdc++.h>` in a C++ file with the minimal set of real
standard headers the code actually uses. Handy for getting GCC-only competitive
programming code to compile under Clang/MSVC, or just cleaning it up.

It is a heuristic, dependency-free Python script: it strips comments and string
literals, scans the remaining code for known standard-library symbols, maps those
to headers, and swaps the `bits/stdc++.h` line for the alphabetically sorted header set.

## Usage

```sh
./bits-replacer.py sol.cpp                 # preview a diff, file untouched (default)
./bits-replacer.py sol.cpp --stdout        # print the transformed file to stdout
./bits-replacer.py sol.cpp --apply         # rewrite in place, writes sol.cpp.bak
./bits-replacer.py sol.cpp --apply --no-backup
./bits-replacer.py sol.cpp --verify        # compile-check the result with -fsyntax-only
./bits-replacer.py sol.cpp --full          # don't minimise: inline all std headers
./bits-replacer.py a.cpp b.cpp c.cpp       # multiple files
```

## Example

Given `sol.cpp`:

```cpp
#include <bits/stdc++.h>
using namespace std;

int main() {
    int n;
    cin >> n;
    vector<int> a(n);
    for (auto &x : a) cin >> x;
    sort(a.begin(), a.end());
    long long total = accumulate(a.begin(), a.end(), 0LL);
    cout << a.front() << " " << a.back() << " " << total << "\n";
    cout << fixed << setprecision(2) << sqrt((double)total) << endl;
}
```

`./bits-replacer.py sol.cpp` prints the proposed diff and leaves the file untouched:

```diff
--- sol.cpp
+++ sol.cpp (proposed)
@@ -1,4 +1,10 @@
-#include <bits/stdc++.h>
+#include <algorithm>
+#include <cmath>
+#include <iomanip>
+#include <iostream>
+#include <iterator>
+#include <numeric>
+#include <vector>
 using namespace std;
```

Pipe a clean, transformed file somewhere else (status messages go to stderr, so
the redirect stays clean):

```sh
./bits-replacer.py sol.cpp --stdout > sol.portable.cpp
```

Or rewrite it in place and confirm it still builds in one step:

```sh
./bits-replacer.py sol.cpp --apply --verify
# sol.cpp: 7 headers: algorithm cmath iomanip iostream iterator numeric vector
#   verify (OK): g++ -fsyntax-only passed
#   applied (backup at sol.cpp.bak)
```

When the code relies on something `bits/stdc++.h` does not actually provide, it
applies what it can and warns about the rest on stderr:

```sh
$ ./bits-replacer.py pbds_sol.cpp --stdout > /dev/null
pbds_sol.cpp: 1 headers: iostream
  warning: __builtin_popcount: __builtin_* are compiler intrinsics (no header)
  warning: __int128: __int128 is a GCC/Clang type extension (no header, GCC/Clang only)
```

## Notes and limitations

- The mapping is conservative: when a symbol could come from more than one
  header, all candidates are emitted. A false positive only adds an unused
  header (harmless); a missed header is the failure mode, so run `--verify`
  before trusting the output on a non-GCC compiler.
- `--verify` uses `g++` if present, otherwise `clang++`, with `-std=c++17
  -fsyntax-only`. Change the standard in `verify_compiles` if you need another.
- It warns (but cannot fix) GCC-only usage that `bits/stdc++.h` does not really
  provide anyway: `__gnu_pbds` / `gp_hash_table` (needs `ext/pb_ds` headers),
  `__int128`, and `__builtin_*` intrinsics.
- The symbol table in `HEADER_SYMBOLS` covers common CP usage. If your code uses
  something exotic and `--verify` fails, add the symbol there.

## Why not include-what-you-use?

[IWYU](https://include-what-you-use.org/) is the accurate, Clang-AST-based tool
for this and is the right choice for real projects. This script trades that
accuracy for zero setup: a single file, only needs Python, runs anywhere.
