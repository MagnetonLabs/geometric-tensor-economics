module

public import Mathlib.Analysis.SpecificLimits.Basic
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring

/-!
# Identification of paired loss when one quote is missing

The loss contrast is computed for fixed forecasts on a common scalar
outcome. The bounds vary a missing end quote only. An interval per row
does not require a probability model. Attaining the aggregate extremes
requires that the rows may be completed separately.
-/

@[expose] public section
noncomputable section
namespace GTE.MedianBounds

/-- The second order statistic, written symmetrically in the three pairwise minima. -/
def middle (a b z : ℝ) : ℝ := max (min a b) (max (min a z) (min b z))

theorem middle_between (a b z : ℝ) :
    min a b ≤ middle a b z ∧ middle a b z ≤ max a b := by
  unfold middle
  rw [← min_max_distrib_right]
  exact ⟨le_max_left _ _, max_le min_le_max (min_le_left _ _)⟩

theorem middle_range (a b y : ℝ) :
    (∃ z : ℝ, middle a b z = y) ↔ min a b ≤ y ∧ y ≤ max a b := by
  constructor
  · rintro ⟨z, rfl⟩
    exact middle_between a b z
  · rintro ⟨hl, hu⟩
    refine ⟨y, ?_⟩
    unfold middle
    rw [← min_max_distrib_right, min_eq_right hu, max_eq_right hl]

/-- With only one survivor, a median can take any real value. -/
theorem one_quote_free (a y : ℝ) : ∃ z w : ℝ, middle a z w = y :=
  ⟨y, (middle_range a y y).mpr ⟨min_le_right _ _, le_max_right _ _⟩⟩

def gain (a b y : ℝ) : ℝ := (y - a)^2 - (y - b)^2

def line (s c y : ℝ) : ℝ := s * y + c

theorem gain_line (a b y : ℝ) :
    gain a b y = line (2 * (b - a)) (a ^ 2 - b ^ 2) y := by
  unfold gain line
  ring

/-- The interaction must be evaluated with one common endpoint. -/
theorem interaction_line (a b c d y : ℝ) :
    gain c d y - gain a b y =
      line (2 * ((d - c) - (b - a))) (c ^ 2 - d ^ 2 - (a ^ 2 - b ^ 2)) y := by
  unfold gain line
  ring

theorem gain_unrestricted {a b : ℝ} (hne : a ≠ b) (g : ℝ) : ∃ y, gain a b y = g := by
  have hab : b - a ≠ 0 := sub_ne_zero.mpr (Ne.symm hne)
  refine ⟨(g - (a ^ 2 - b ^ 2)) / (2 * (b - a)), ?_⟩
  rw [gain_line]
  unfold line
  field_simp
  ring

def low (s c l u : ℝ) := min (line s c l) (line s c u)
def high (s c l u : ℝ) := max (line s c l) (line s c u)

theorem line_between (s c : ℝ) {l u x : ℝ} (hl : l ≤ x) (hu : x ≤ u) :
    low s c l u ≤ line s c x ∧ line s c x ≤ high s c l u := by
  unfold low high line
  rcases le_total 0 s with hs | hs
  · exact ⟨(min_le_left _ _).trans (add_le_add_left (mul_le_mul_of_nonneg_left hl hs) _),
      (add_le_add_left (mul_le_mul_of_nonneg_left hu hs) _).trans (le_max_right _ _)⟩
  · exact ⟨(min_le_right _ _).trans (add_le_add_left (mul_le_mul_of_nonpos_left hu hs) _),
      (add_le_add_left (mul_le_mul_of_nonpos_left hl hs) _).trans (le_max_left _ _)⟩

theorem line_width (s c : ℝ) {l u : ℝ} (h : l ≤ u) :
    high s c l u - low s c l u = |s| * (u - l) := by
  unfold low high line
  rw [max_sub_min_eq_abs, add_sub_add_right_eq_sub, ← mul_sub, abs_mul,
      abs_of_nonneg (sub_nonneg.mpr h)]

section Aggregate
variable {ι : Type*} (t : Finset ι) (s c l u : ι → ℝ)

theorem aggregate_bounds (x : ι → ℝ) (hx : ∀ i ∈ t, l i ≤ x i ∧ x i ≤ u i) :
    (∑ i ∈ t, low (s i) (c i) (l i) (u i)) ≤ (∑ i ∈ t, line (s i) (c i) (x i)) ∧
    (∑ i ∈ t, line (s i) (c i) (x i)) ≤ ∑ i ∈ t, high (s i) (c i) (l i) (u i) := by
  have h := fun i (hi : i ∈ t) => line_between (s i) (c i) (hx i hi).1 (hx i hi).2
  exact ⟨Finset.sum_le_sum fun i hi => (h i hi).1, Finset.sum_le_sum fun i hi => (h i hi).2⟩

/-- Both extrema are attained by selecting an interval endpoint in each row. -/
theorem aggregate_sharp :
    ∃ x y : ι → ℝ, (∀ i, (x i = l i ∨ x i = u i) ∧ (y i = l i ∨ y i = u i)) ∧
      (∑ i ∈ t, line (s i) (c i) (x i)) = (∑ i ∈ t, low (s i) (c i) (l i) (u i)) ∧
      (∑ i ∈ t, line (s i) (c i) (y i)) = ∑ i ∈ t, high (s i) (c i) (l i) (u i) := by
  let x := fun i => if line (s i) (c i) (l i) ≤ line (s i) (c i) (u i) then l i else u i
  let y := fun i => if line (s i) (c i) (l i) ≤ line (s i) (c i) (u i) then u i else l i
  refine ⟨x, y, ?_, Finset.sum_congr rfl ?_, Finset.sum_congr rfl ?_⟩
  · intro i
    unfold x y
    split <;> simp
  · intro i _
    unfold x low
    split
    · exact (min_eq_left (by assumption)).symm
    · exact (min_eq_right (le_of_not_ge (by assumption))).symm
  · intro i _
    unfold y high
    split
    · exact (max_eq_right (by assumption)).symm
    · exact (max_eq_left (le_of_not_ge (by assumption))).symm

theorem aggregate_width (h : ∀ i ∈ t, l i ≤ u i) :
    (∑ i ∈ t, high (s i) (c i) (l i) (u i)) -
    (∑ i ∈ t, low (s i) (c i) (l i) (u i)) = ∑ i ∈ t, |s i| * (u i - l i) := by
  rw [← Finset.sum_sub_distrib]
  exact Finset.sum_congr rfl fun i hi => line_width (s i) (c i) (h i hi)

end Aggregate
end GTE.MedianBounds
