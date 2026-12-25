#include "util.h"


int show_to_user(point_set_t* P_raw, point_set_t* S, std::set<int> selected_dimensions, point_t* u){
    int m = selected_dimensions.size();
    int size = S->numberOfPoints;

    // print S
    printf("S:\n");
    for (int j = 0; j < size; ++j) {
        printf("Point %d: ", j);
        for (int k = 0; k < m; ++k) {
            printf("%f ", S->points[j]->coord[k]);
        }
        printf("\n");
    }

    printf("Please choose the option you favor more:\n");
    printf("|%10s", "Options");
    for (int j = 0; j < m; ++j) {
        printf("|%10d", *next(selected_dimensions.begin(), j));
    }
    printf("|\n");
    printf("------------------------------------------------------------------------------\n");

    for (int j = 0; j < size; ++j) {
        printf("|%10s", ("Option" + std::to_string(j+1)).c_str());
        for (int k = 0; k < m; ++k) {
            printf("|%10.3f", P_raw->points[S->points[j]->id]->coord[*next(selected_dimensions.begin(), k)]);
        }
        printf("|\n");
    }
    printf("------------------------------------------------------------------------------\n");
    printf("Your choice (0 for not interested): ");
    int maxIdx = -1;
    // scanf("%d", &maxIdx);
    // while the input is not in {0,1,2,...,size}
    while (maxIdx != 0 && maxIdx != 1 && maxIdx != 2 && maxIdx != -99){
        int rc = scanf("%d", &maxIdx);
        if (rc == EOF) maxIdx = -99; // nobody is left to answer
        else if (rc == 0) scanf("%*s"); // not a number
    }
    return maxIdx==-99 ? -99 : maxIdx-1;
    // // construct u_selected
    // point_t* u_selected = alloc_point(m);
    // for (int j = 0; j < m; ++j) {
    //     u_selected->coord[j] = u->coord[*next(selected_dimensions.begin(), j)];
    // }
    // double max = 0;
    // int max_i = 0;
    // for (int j = 0; j < size; ++j) {
    //     double value = dot_prod(u_selected, S->points[j]);
    //     if (value > max) {
    //         max = value;
    //         max_i = j;
    //     }
    // }
    // max_i = max > 0 ? max_i : -1;
    // printf("max_i: %d\n", max_i);
    // release_point(u_selected);
    // return max_i;
}


point_set_t* generate_S(point_set_t* P_raw, point_set_t* P, std::set<int> selected_dimensions, int size){
    //Restrict D to dimensions i*d_hat, i*d_hat+1, ..., i*d_hat+d_hat-1
    int n = P->numberOfPoints;
    point_set_t* D = alloc_point_set(n);
    for (int j=0;j<n;++j){
        D->points[j] = alloc_point(selected_dimensions.size());
        D->points[j]->id = P->points[j]->id;
        for (int p=0;p<selected_dimensions.size();++p){
            D->points[j]->coord[p] = P->points[j]->coord[*next(selected_dimensions.begin(), p)];
        }
    }
    point_set_t* S = alloc_point_set(size);
    // select randomly size points from D
    // create a random number generator
    std::random_device rd;
    std::mt19937 gen(rd());
    std::uniform_int_distribution<int> dis(0, n-1);
    // select size points from D, and draw again if the user could not tell a new one from the others
    std::vector<int> chosen;
    for (int draws = 1; chosen.size() < size; ++draws) {
        int idx = dis(gen);
        bool is_new = true;
        for (int other : chosen) {
            if (look_alike(P_raw->points[P->points[idx]->id], P_raw->points[P->points[other]->id], selected_dimensions)) is_new = false;
        }
        if (is_new || draws > 1000) chosen.push_back(idx); // give up if all of them look the same
    }
    for (int j = 0; j < size; ++j) {
        int idx = chosen[j];
        // S->points[j] = D->points[idx];
        // allocate a new point
        S->points[j] = alloc_point(selected_dimensions.size());
        S->points[j]->id = D->points[idx]->id;
        for (int p=0;p<selected_dimensions.size();++p){
            S->points[j]->coord[p] = D->points[idx]->coord[p];
        }
    }
    release_point_set(D, true);
    return S;
}