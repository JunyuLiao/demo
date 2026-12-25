# Third-party code and data

The MIT license in [LICENSE](LICENSE) covers the original work in this
repository. It does not replace the terms of the components below.

## QHull 2012.1

- Location: `engine/third_party/qhull/`
- Copyright (c) 1993-2012 C.B. Barber and The Geometry Center
- License: [COPYING.txt](engine/third_party/qhull/COPYING.txt). The original
  source is available from [www.qhull.org](http://www.qhull.org).

This copy is modified. `io.c` prints coordinates in fixed notation, which avoids
very small exponents, and skips some facet output. That change is signed
"modified by Min" in the source. `poly.c`, `poly.h` and `poly2.c` add
`my_qh_*` helper functions. `global.c` and `libqhull.c` differ from the release
in whitespace only.

## Solver utilities

- Location: `engine/solvers/`

These files implement published regret-minimization algorithms and carry no
license header of their own:

- Sphere: M. Xie, R. C.-W. Wong, J. Li, C. Long, A. Lall. *Efficient k-Regret
  Query Algorithm with Restriction-Free Bound for Any Dimensionality.* SIGMOD 2018.
- UH-Random: M. Xie, R. C.-W. Wong, A. Lall. *Strongly Truthful Interactive
  Regret Minimization.* SIGMOD 2019.

## GLPK

- Not bundled. The engines link to the GLPK library installed on the system.
- License: GPL-3.0-or-later. Compiled engines that you redistribute must follow it.

`engine/third_party/glpk/glpk.h` is a copy of the GLPK 5.0 header. The build does
not use it.

## Car dataset

`data/car.txt` is derived from the U.S. EPA's
[Automotive Trends data](https://www.epa.gov/automotive-trends/explore-automotive-trends-data).
