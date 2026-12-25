# Native engines for the interactive study.
#
#   make                 build both engines the web app needs (into bin/)
#   make web-real        Part I engine:  FHDR
#   make uh-random       Part II engine: UH-Random on preselected attributes
#   make cli             optional terminal version of FHDR
#   make test            build the engines, then run the Python tests
#   make clean           remove build products and solver scratch files
#
# Override the toolchain when needed:
#   make CXX=g++-14 GLPK_PREFIX=/path/to/glpk

BIN   := bin
BUILD := build

# ---- Compiler: clang++ on macOS, g++ on Linux ------------------------------
UNAME_S := $(shell uname -s)
ifeq ($(origin CXX),default)
CXX := $(if $(filter Darwin,$(UNAME_S)),clang++,g++)
endif

# ---- GLPK: the first prefix that has glpk.h wins ---------------------------
ifeq ($(UNAME_S),Darwin)
GLPK_SEARCH := /opt/homebrew /usr/local /opt/local   # Homebrew (arm64, x86_64), MacPorts
else
GLPK_SEARCH := /usr /usr/local
endif
GLPK_PREFIX ?= $(firstword $(foreach p,$(GLPK_SEARCH),$(if $(wildcard $(p)/include/glpk.h),$(p))))

# /usr is already on the default search path.
ifneq ($(GLPK_PREFIX),/usr)
GLPK_CXXFLAGS := -I$(GLPK_PREFIX)/include
GLPK_LDFLAGS  := -L$(GLPK_PREFIX)/lib
endif

# ---- Flags -----------------------------------------------------------------
# -iquote: QHull ships headers named stat.h, io.h and random.h, which must never
#          shadow <system> headers.
# -w:      the solver and QHull sources predate C++17 and are noisy.
CXXFLAGS ?= -Ofast
CPPFLAGS += -iquote engine/third_party/qhull $(GLPK_CXXFLAGS) -MMD -MP
COMPILE   = $(CXX) -std=c++17 -w $(CXXFLAGS) $(CPPFLAGS)
LINK      = $(CXX) $(CXXFLAGS)
LDLIBS   := $(GLPK_LDFLAGS) -lglpk -lm

# ---- Sources ---------------------------------------------------------------
SHARED := $(wildcard engine/solvers/*.cpp engine/third_party/qhull/*.c) \
          engine/highdim.cpp engine/attribute_subset.cpp

# util_web.cpp and util.cpp implement the same functions; only the first one
# records each answer for the study.
FHDR_SRC := engine/main_web_real.cpp  engine/util_web.cpp $(SHARED)
UH_SRC   := engine/main_uh_random.cpp engine/util.cpp     $(SHARED)
CLI_SRC  := engine/main.cpp           engine/util.cpp     $(SHARED)

objects = $(patsubst engine/%,$(BUILD)/%.o,$(1))

# ---- Targets ---------------------------------------------------------------
.PHONY: all web-real uh-random cli test clean check-glpk

all: web-real uh-random
web-real: $(BIN)/run_web
uh-random: $(BIN)/main_uh_random
cli: $(BIN)/run

$(BIN)/run_web:        $(call objects,$(FHDR_SRC))
$(BIN)/main_uh_random: $(call objects,$(UH_SRC))
$(BIN)/run:            $(call objects,$(CLI_SRC))

$(BIN)/%:
	@mkdir -p $(@D)
	$(LINK) $^ $(LDLIBS) -o $@

$(BUILD)/%.cpp.o: engine/%.cpp | check-glpk
	@mkdir -p $(@D)
	$(COMPILE) -c $< -o $@

# QHull's .c files are compiled as C++, matching how the solvers include it.
$(BUILD)/%.c.o: engine/%.c | check-glpk
	@mkdir -p $(@D)
	$(COMPILE) -x c++ -c $< -o $@

check-glpk:
	@test -f "$(GLPK_PREFIX)/include/glpk.h" || { \
	  echo "GLPK not found. Install it with one of:"; \
	  echo "  brew install glpk              (macOS, Homebrew)"; \
	  echo "  sudo port install glpk         (macOS, MacPorts)"; \
	  echo "  sudo apt-get install libglpk-dev   (Debian/Ubuntu)"; \
	  echo "or pass GLPK_PREFIX=/path/to/glpk"; exit 1; }

test: all
	python3 -m pytest -q tests/

clean:
	rm -rf $(BIN) $(BUILD) output/hyperplane_data output/ext_pt

-include $(patsubst %.o,%.d,$(call objects,$(sort $(FHDR_SRC) $(UH_SRC) $(CLI_SRC))))
