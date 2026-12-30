module

public import Mathlib.Analysis.SpecialFunctions.Log.Basic
public import Mathlib.Analysis.SpecificLimits.Basic
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.NormNum
import Mathlib.Tactic.Positivity
import Mathlib.Tactic.Ring

/-!
# Uniform centering on and off the occupied support

The context is fixed. The two source axes are centered first, then the outcome
axis, as in the V2 estimator. All arithmetic is exact. The leader and flat
examples use deterministic counts and do not posit a law for market data.
-/

@[expose] public section
noncomputable section
namespace GTE.Support
open Filter Topology

/-- Down, neutral and up are `some false`, `none` and `some true`. -/
abbrev Symbol := Option Bool

section Centering
variable {U V : Type*} [Fintype U] [Fintype V]

def average (f : U → ℝ) : ℝ := (∑ u, f u) / Fintype.card U

/-- First remove each column mean, then each residual row mean. -/
def centerPair (f : U → V → ℝ) (u : U) (v : V) : ℝ :=
  let row := fun j => f u j - average (fun i => f i j)
  row v - average row

def centered (L : U → V → Symbol → ℝ) (u : U) (v : V) (y : Symbol) : ℝ :=
  let slice := fun k => centerPair (fun i j => L i j k) u v
  slice y - average slice

def direction (L : U → V → Symbol → ℝ) (u : U) (v : V) : ℝ :=
  L u v (some true) - L u v (some false)

private theorem average_sub (f g : U → ℝ) :
    average (fun i => f i - g i) = average f - average g := by
  simp only [average, Finset.sum_sub_distrib, sub_div]

private theorem centerPair_sub (f g : U → V → ℝ) (u : U) (v : V) :
    centerPair (fun i j => f i j - g i j) u v = centerPair f u v - centerPair g u v := by
  simp only [centerPair, average_sub]
  ring

/-- The outcome mean cancels in an up-minus-down contrast. -/
theorem direction_centered (L : U → V → Symbol → ℝ) :
    direction (centered L) = centerPair (direction L) := by
  funext u v
  unfold direction
  rw [centerPair_sub (fun i j => L i j (some true)) (fun i j => L i j (some false))]
  simp only [centered]
  ring

/-- Add one half to every joint count before forming any marginal. -/
def smooth (N : U → V → Symbol → ℕ) (u : U) (v : V) (y : Symbol) : ℝ :=
  (N u v y : ℝ) + 1/2

def logCounts (N : U → V → Symbol → ℕ) (u : U) (v : V) (y : Symbol) : ℝ :=
  Real.log (smooth N u v y)

def logLaw (N : U → V → Symbol → ℕ) (u : U) (v : V) (y : Symbol) : ℝ :=
  Real.log (smooth N u v y / ∑ k, smooth N u v k)

/-- The paper normalizes first. The code centers log counts. These give
identical tensors because the log normalizer omits the outcome axis. -/
theorem centered_logLaw (N : U → V → Symbol → ℕ) :
    centered (logLaw N) = centered (logCounts N) := by
  let normalizer := fun u v => Real.log (∑ k, smooth N u v k)
  have h : logLaw N = fun u v k => logCounts N u v k - normalizer u v := by
    funext u v k
    have pos : ∀ y, 0 < smooth N u v y := by
      intro y
      unfold smooth
      positivity
    exact Real.log_div (pos k).ne'
      (Finset.sum_pos (fun y _ => pos y) Finset.univ_nonempty).ne'
  funext u v y
  have hc : average (fun _ : Symbol => centerPair normalizer u v) =
      centerPair normalizer u v := by
    simp [average, Symbol]
  rw [h]
  simp only [centered, centerPair_sub, average_sub, hc]
  ring

end Centering

/-- Log odds that depend on the first source on the occupied corners and
vanish on the neutral row and column. -/
def corners (c : ℝ) : Symbol → Symbol → ℝ
  | some u, some _ => if u then c else -c
  | _, _ => 0

/-- Restrict both source alphabets while leaving outcomes untouched. -/
def restrict {A : Type*} (f : Symbol → Symbol → A) (u v : Bool) : A :=
  f (some u) (some v)

/-- Uniform three-level centering retains one third of each visited contrast. -/
theorem uniform_corner (c : ℝ) (u v : Bool) :
    centerPair (corners c) (some u) (some v) = (if u then c else -c) / 3 := by
  cases u <;> simp [centerPair, average, Symbol, Fintype.sum_option, corners] <;> ring

/-- On the occupied two-by-two table the same contrast vanishes. -/
theorem restricted_corner (c : ℝ) (u v : Bool) :
    centerPair (restrict (corners c)) u v = 0 := by
  cases u <;> simp [centerPair, average, restrict, corners]
  ring

/-- Each occupied corner has n errors and 9n correct signs. The second
message has no effect on any outcome count on this support. -/
def leader (n : ℕ) : Symbol → Symbol → Symbol → ℕ
  | some u, some _, some y => if u = y then 9 * n else n
  | _, _, _ => 0

/-- The unsmoothed conditional law on each occupied corner depends only
on u. The outcome agrees with u with frequency 9/10 for both values of v. -/
theorem leader_conditional (n : ℕ) (hn : 0 < n) (u v : Bool) (y : Symbol) :
    (leader n (some u) (some v) y : ℝ) /
      (∑ k, (leader n (some u) (some v) k : ℝ)) =
      (if y = none then 0 else if y = some u then 9/10 else 1/10) := by
  have h : 0 < (n : ℝ) := by exact_mod_cast hn
  have mass : (∑ k, (leader n (some u) (some v) k : ℝ)) = 10 * (n : ℝ) := by
    cases u <;> simp [Symbol, Fintype.sum_option, leader] <;> ring
  rw [mass, div_eq_iff (by positivity)]
  cases y with
  | none => simp [leader]
  | some k => cases k <;> cases u <;> simp [leader] <;> ring

def contrast (n : ℕ) : ℝ :=
  Real.log ((9 * (n : ℝ) + 1/2) / ((n : ℝ) + 1/2))

/-- This includes the empty middle row and column, where both smoothed
counts are exactly one half. -/
theorem leader_direction (n : ℕ) :
    direction (logCounts (leader n)) = corners (contrast n) := by
  have h : contrast n = Real.log (9 * (n : ℝ) + 1/2) - Real.log ((n : ℝ) + 1/2) :=
    Real.log_div (by positivity) (by positivity)
  rw [h]
  funext i j
  cases i with
  | none => simp [direction, logCounts, smooth, leader, corners]
  | some u =>
    cases j with
    | none => simp [direction, logCounts, smooth, leader, corners]
    | some v => cases u <;> simp [direction, logCounts, smooth, leader, corners]

/-- Exact finite-sample directional feature at every occupied corner. -/
theorem leader_full (n : ℕ) (u v : Bool) :
    direction (centered (logCounts (leader n))) (some u) (some v) =
      (if u then contrast n else -contrast n) / 3 := by
  rw [direction_centered, leader_direction, uniform_corner]

/-- Restrict the source alphabets before centering. Every outcome coordinate
vanishes, with the full three-level outcome alphabet retained. -/
theorem leader_supported (n : ℕ) (u v : Bool) (y : Symbol) :
    centered (restrict (logCounts (leader n))) u v y = 0 := by
  have hz (k : Symbol) :
      centerPair (fun i j => restrict (logCounts (leader n)) i j k) u v = 0 := by
    cases k <;> simp [centerPair, restrict, average, logCounts, smooth, leader]
    <;> ring
  simp [centered, hz, average]

/-- An occupied positive corner has a strictly positive directional feature
for every positive replication count. -/
theorem leader_positive (n : ℕ) (hn : 0 < n) :
    0 < direction (centered (logCounts (leader n))) (some true) (some true) := by
  simp only [leader_full, ite_true]
  apply div_pos _ (by norm_num)
  apply Real.log_pos
  rw [one_lt_div (by positivity)]
  have h : 0 < (n : ℝ) := by exact_mod_cast hn
  linarith

/-- Replicating the exact table arbitrarily often leaves a nonzero limit. -/
theorem leader_limit :
    Tendsto (fun n : ℕ =>
      direction (centered (logCounts (leader n))) (some true) (some true))
      atTop (𝓝 (Real.log 9 / 3)) ∧ 0 < Real.log 9 / 3 := by
  refine ⟨?_, div_pos (Real.log_pos (by norm_num)) (by norm_num)⟩
  have ht : Tendsto (fun n : ℕ => (n : ℝ) + 1/2) atTop atTop :=
    tendsto_atTop_mono (fun _ => le_add_of_nonneg_right (by norm_num : (0 : ℝ) ≤ 1/2))
      tendsto_natCast_atTop_atTop
  have hq : Tendsto (fun n : ℕ => (9 * (n : ℝ) + 1/2) / ((n : ℝ) + 1/2))
      atTop (𝓝 9) := by
    have h := (ht.const_div_atTop 4).const_sub 9
    rw [sub_zero] at h
    refine Tendsto.congr ?_ h
    intro n
    have hn : 0 < (n : ℝ) + 1/2 := by positivity
    field_simp
    ring
  simp only [leader_full, ite_true, contrast]
  exact (hq.log (by norm_num)).div_const 3

section Flat

/-- A context with no non-flat outcomes. The input table only counts pairs. -/
def flatOnly (t : Symbol → Symbol → ℕ) (u v y : Symbol) : ℕ :=
  if y.isSome then 0 else t u v

def flatShare (w : Symbol → ℝ) : ℝ := w none / ∑ k, w k

def pairFlat (k : ℕ) : ℝ := ((k : ℝ) + 1/2) / ((k : ℝ) + 3/2)

def ownFlat (n : ℕ) : ℝ := ((n : ℝ) + 9/2) / ((n : ℝ) + 27/2)

/-- Given the pair, one half-count goes to each of the three outcomes. -/
theorem flat_pair (t : Symbol → Symbol → ℕ) (u v : Symbol) :
    flatShare (smooth (flatOnly t) u v) = pairFlat (t u v) := by
  simp [flatShare, smooth, flatOnly, Symbol, Fintype.sum_option, pairFlat]
  ring

/-- Marginalizing the full smoothed tensor charges nine half-counts
for each outcome, including contributions from unobserved pairs. -/
theorem flat_prior (t : Symbol → Symbol → ℕ) :
    flatShare (fun y => ∑ u, ∑ v, smooth (flatOnly t) u v y) =
      ownFlat (∑ u, ∑ v, t u v) := by
  simp [flatShare, smooth, flatOnly, Symbol, Fintype.sum_option, ownFlat]
  ring

/-- For any nonnegative integer counts, the threshold has no asymptotic
or probabilistic qualification. In a table k ≤ n follows from summation. -/
theorem flat_probability_iff (n k : ℕ) : ownFlat n < pairFlat k ↔ n < 9 * k := by
  unfold ownFlat pairFlat
  rw [div_lt_div_iff₀ (by positivity) (by positivity)]
  have cast : n < 9 * k ↔ (n : ℝ) < 9 * (k : ℝ) := by norm_cast
  rw [cast]
  constructor <;> intro h <;> linarith

/-- Sign of the fitted pointwise log score on a flat response. -/
theorem flat_log_gain_iff (n k : ℕ) :
    0 < Real.log (pairFlat k / ownFlat n) ↔ n < 9 * k := by
  have hp : 0 < pairFlat k := by
    unfold pairFlat
    positivity
  have ho : 0 < ownFlat n := by
    unfold ownFlat
    positivity
  rw [Real.log_pos_iff (div_pos hp ho).le, one_lt_div ho, flat_probability_iff]

end Flat

end GTE.Support
