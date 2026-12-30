module

public import Mathlib.Analysis.SpecificLimits.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Ring
import Mathlib.Tactic.LinearCombination

/-! Finite edge costs, a shared label on three sites, and quadratic price clearing. -/

@[expose] public section
noncomputable section
namespace GTE

section Graph

variable {E : Type*} (s : Finset E) (d I : E → ℝ)

/-- Each edge identifier has a distance and an information load. -/
def cost : ℝ := ∑ e ∈ s, d e * I e

theorem cost_nonneg (hd : ∀ e ∈ s, 0 ≤ d e) (hI : ∀ e ∈ s, 0 ≤ I e) :
    0 ≤ cost s d I :=
  Finset.sum_nonneg fun e he => mul_nonneg (hd e he) (hI e he)

theorem cost_mono {d' J : E → ℝ} (hd : ∀ e ∈ s, 0 ≤ d e)
    (hI : ∀ e ∈ s, 0 ≤ I e) (hdd : ∀ e ∈ s, d e ≤ d' e)
    (hIJ : ∀ e ∈ s, I e ≤ J e) : cost s d I ≤ cost s d' J :=
  Finset.sum_le_sum fun e he => mul_le_mul (hdd e he) (hIJ e he) (hI e he)
    ((hd e he).trans (hdd e he))

theorem cost_subset {t : Finset E} (hst : s ⊆ t)
    (hd : ∀ e ∈ t, 0 ≤ d e) (hI : ∀ e ∈ t, 0 ≤ I e) :
    cost s d I ≤ cost t d I :=
  Finset.sum_le_sum_of_subset_of_nonneg hst fun e he _ => mul_nonneg (hd e he) (hI e he)

theorem cost_union [DecidableEq E] {t : Finset E} (h : Disjoint s t) :
    cost (s ∪ t) d I = cost s d I + cost t d I :=
  Finset.sum_union h

theorem cost_add (J : E → ℝ) :
    cost s d (fun e => I e + J e) = cost s d I + cost s d J := by
  simp only [cost, mul_add, Finset.sum_add_distrib]

theorem cost_bounds {a b : ℝ} (ha : ∀ e ∈ s, a ≤ d e) (hb : ∀ e ∈ s, d e ≤ b)
    (hI : ∀ e ∈ s, 0 ≤ I e) :
    a * ∑ e ∈ s, I e ≤ cost s d I ∧ cost s d I ≤ b * ∑ e ∈ s, I e := by
  rw [Finset.mul_sum, Finset.mul_sum]
  exact ⟨Finset.sum_le_sum fun e he => mul_le_mul_of_nonneg_right (ha e he) (hI e he),
    Finset.sum_le_sum fun e he => mul_le_mul_of_nonneg_right (hb e he) (hI e he)⟩

theorem resource_bound {a B : ℝ} (ha : 0 < a) (hd : ∀ e ∈ s, a ≤ d e)
    (hI : ∀ e ∈ s, 0 ≤ I e) (hB : cost s d I ≤ B) :
    ∑ e ∈ s, I e ≤ B / a := by
  rw [le_div_iff₀ ha, mul_comm, Finset.mul_sum]
  exact le_trans (Finset.sum_le_sum fun e he =>
    mul_le_mul_of_nonneg_right (hd e he) (hI e he)) hB

end Graph

/-- The per-unit price specified by the three-site shared-label model. -/
def shared (a b c : ℝ) : ℝ := (a + b + c) / 2

def increment (a b c : ℝ) : ℝ := (b + c - a) / 2

theorem shared_extension (a b c : ℝ) :
    shared a b c = a + increment a b c := by
  unfold shared increment
  ring

theorem increment_bounds {a b c : ℝ}
    (ha : a ≤ b + c) (hb : b ≤ a + c) (hc : c ≤ a + b) :
    0 ≤ increment a b c ∧ increment a b c ≤ min b c := by
  unfold increment
  exact ⟨by linarith, le_min (by linarith) (by linarith)⟩

theorem extension_bounds {a b c q : ℝ}
    (ha : a ≤ b + c) (hb : b ≤ a + c) (hc : c ≤ a + b) (hq : 0 ≤ q) :
    a * q ≤ shared a b c * q ∧ shared a b c * q ≤ (a + min b c) * q := by
  rw [shared_extension]
  obtain ⟨hl, hu⟩ := increment_bounds ha hb hc
  exact ⟨mul_le_mul_of_nonneg_right (le_add_of_nonneg_right hl) hq,
    mul_le_mul_of_nonneg_right (add_le_add_right hu a) hq⟩

section Prices

variable {A : Type*} (s : Finset A) (w x : A → ℝ)

def price : ℝ := (∑ i ∈ s, w i * x i) / ∑ i ∈ s, w i

def loss (p : ℝ) : ℝ := ∑ i ∈ s, w i * (p - x i)^2

theorem clears (hw : 0 < ∑ i ∈ s, w i) :
    ∑ i ∈ s, w i * (price s w x - x i) = 0 := by
  simp only [mul_sub, Finset.sum_sub_distrib, ← Finset.sum_mul]
  rw [price, mul_div_cancel₀ _ hw.ne', sub_self]

theorem loss_gap (hw : 0 < ∑ i ∈ s, w i) (p : ℝ) :
    loss s w x p - loss s w x (price s w x) =
      (∑ i ∈ s, w i) * (p - price s w x)^2 := by
  let m := price s w x
  calc
    _ = ∑ i ∈ s, (w i * (p - m)^2 + w i * (m - x i) * (2 * (p - m))) := by
      rw [loss, loss, ← Finset.sum_sub_distrib]
      apply Finset.sum_congr rfl
      intro i _
      unfold m
      ring
    _ = _ := by
      rw [Finset.sum_add_distrib, ← Finset.sum_mul, ← Finset.sum_mul,
        show ∑ i ∈ s, w i * (m - x i) = 0 from clears s w x hw, zero_mul, add_zero]

theorem unique_minimizer (hw : 0 < ∑ i ∈ s, w i) (p : ℝ) :
    (∀ q, loss s w x p ≤ loss s w x q) ↔ p = price s w x := by
  constructor
  · intro h
    by_contra hne
    have hg := mul_pos hw (sq_pos_of_ne_zero (sub_ne_zero.mpr hne))
    rw [← loss_gap s w x hw p] at hg
    exact (not_lt_of_ge (h _)) (sub_pos.mp hg)
  · rintro rfl q
    exact sub_nonneg.mp ((loss_gap s w x hw q).symm ▸
      mul_nonneg hw.le (sq_nonneg (q - price s w x)) :
      0 ≤ loss s w x q - loss s w x (price s w x))

theorem price_interval (hw : 0 < ∑ i ∈ s, w i) (hn : ∀ i ∈ s, 0 ≤ w i)
    {a b : ℝ} (hx : ∀ i ∈ s, a ≤ x i ∧ x i ≤ b) :
    a ≤ price s w x ∧ price s w x ≤ b := by
  rw [price, le_div_iff₀ hw, div_le_iff₀ hw, mul_comm a, mul_comm b,
    Finset.sum_mul, Finset.sum_mul]
  exact ⟨Finset.sum_le_sum fun i hi => mul_le_mul_of_nonneg_left (hx i hi).1 (hn i hi),
    Finset.sum_le_sum fun i hi => mul_le_mul_of_nonneg_left (hx i hi).2 (hn i hi)⟩

theorem price_stability (hw : 0 < ∑ i ∈ s, w i) (hn : ∀ i ∈ s, 0 ≤ w i)
    (y : A → ℝ) {ε : ℝ} (h : ∀ i ∈ s, |x i - y i| ≤ ε) :
    |price s w x - price s w y| ≤ ε := by
  have hb := price_interval s w (fun i => x i - y i) hw hn
    (fun i hi => abs_le.mp (h i hi))
  simp only [price, mul_sub, Finset.sum_sub_distrib, sub_div] at hb
  exact abs_le.mpr hb

end Prices

open Filter Topology

/-- Fixed target and constant adjustment fraction. -/
def update (α m p : ℝ) : ℝ := (1 - α) * p + α * m

theorem update_error (α m p : ℝ) (n : ℕ) :
    (update α m)^[n] p - m = (1 - α)^n * (p - m) := by
  induction n with
  | zero => simp
  | succ n ih =>
    rw [Function.iterate_succ_apply', update, pow_succ]
    linear_combination (1 - α) * ih

theorem update_tendsto {α : ℝ} (hα : 0 < α) (hu : α ≤ 1) (m p : ℝ) :
    Tendsto (fun n : ℕ => (update α m)^[n] p) atTop (𝓝 m) := by
  have h := tendsto_pow_atTop_nhds_zero_of_lt_one (sub_nonneg.mpr hu) (sub_lt_self 1 hα)
  have ht := (h.mul_const (p - m)).add_const m
  simpa only [← update_error, sub_add_cancel, zero_mul, zero_add] using ht

end GTE
