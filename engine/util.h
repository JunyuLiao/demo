#include "solvers/data_utility.h"
#include "solvers/operation.h"
#include "solvers/sphere.h"
#include "solvers/GeoGreedy.h"
#include "solvers/DMM.h"
#include "solvers/lp.h"
#include <iostream>
#include "stdlib.h"
#include "stdio.h"
#include "time.h"
#include <cmath>
#include <chrono>
#include <random>
#include <set>
#include <vector>
#include <algorithm>
#include "solvers/data_struct.h"
#include "solvers/read_write.h"
#include "solvers/maxUtility.h"
#include "attribute_subset.h"
#include "solvers/medianhull.h"
#include <ctime>
using namespace std;

int show_to_user(point_set_t* P_raw, point_set_t* S, std::set<int> selected_dimensions, point_t* u);

point_set_t* generate_S(point_set_t* P_raw, point_set_t* P, std::set<int> selected_dimensions, int size);