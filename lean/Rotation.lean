module

public import Mathlib.Algebra.Order.Archimedean.Real.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Ring

/-! Rotation of the target in a triangle and the segment equation for log odds. -/

@[expose] public section
namespace GTE

/-- The two rotated costs sum to the fixed edge length. -/
theorem rotation_cost_sum (dij dik djk : ℝ) :
    (dij + dik - djk) / 2 + (dij + djk - dik) / 2 = dij := by
  ring

/-- On the nonnegative half-line, invariance under moving the third point
to a segment endpoint forces linear log odds without assuming continuity. -/
theorem rotation_linear (f : ℝ → ℝ) (hz : f 0 = 0)
    (hn : ∀ x : ℝ, 0 ≤ x → 0 ≤ f x)
    (hr : ∀ s t : ℝ, 0 ≤ s → 0 ≤ t → f s + f t = f 0 + f (s + t))
    (x : ℝ) (hx : 0 ≤ x) : f x = x * f 1 := by
  have add (s t : ℝ) (hs : 0 ≤ s) (ht : 0 ≤ t) : f (s + t) = f s + f t := by
    simpa [hz] using (hr s t hs ht).symm
  have mono : MonotoneOn f (Set.Ici 0) := by
    intro a ha b _ hab
    have hd := sub_nonneg.mpr hab
    simpa [← add a (b - a) ha hd] using le_add_of_nonneg_right (a := f a) (hn _ hd)
  have scale (a : ℝ) (ha : 0 ≤ a) (n : ℕ) : f (n * a) = n * f a := by
    induction n with
    | zero => simp [hz]
    | succ n ih =>
      rw [Nat.cast_succ, add_mul, one_mul, add _ _ (mul_nonneg (Nat.cast_nonneg n) ha) ha,
        ih, add_mul, one_mul]
  have whole (m : ℕ) : f m = m * f 1 := by simpa using scale 1 zero_le_one m
  -- Both n-scaled values lie between the same consecutive multiples of f(1).
  by_contra h
  obtain ⟨n, hn'⟩ := exists_nat_gt (f 1 / |f x - x * f 1|)
  have large := (div_lt_iff₀ (abs_pos.mpr (sub_ne_zero.mpr h))).mp hn'
  let m := ⌊(n : ℝ) * x⌋₊
  have lo : (m : ℝ) ≤ n * x := Nat.floor_le (mul_nonneg (Nat.cast_nonneg n) hx)
  have hi : (n : ℝ) * x ≤ ↑(m + 1 : ℕ) := by
    rw [Nat.cast_succ]
    exact (Nat.lt_floor_add_one _).le
  have lower := mono (Nat.cast_nonneg m) ((Nat.cast_nonneg m).trans lo) lo
  have upper := mono ((Nat.cast_nonneg m).trans lo) (Nat.cast_nonneg (m + 1)) hi
  rw [whole, scale x hx] at lower
  rw [whole, scale x hx, Nat.cast_succ] at upper
  have hlo := mul_le_mul_of_nonneg_right lo (hn 1 zero_le_one)
  have hhi := mul_le_mul_of_nonneg_right hi (hn 1 zero_le_one)
  rw [Nat.cast_succ] at hhi
  rcases abs_cases (f x - x * f 1) with hpos | hneg
  · rw [hpos.1] at large
    linarith
  · rw [hneg.1] at large
    linarith

/-- The triangle inequalities put both arguments in the domain of linearity. -/
theorem rotation_sum (f : ℝ → ℝ) (slope dij dik djk : ℝ)
    (hf : ∀ s : ℝ, 0 ≤ s → f s = s * slope)
    (hi : djk ≤ dij + dik) (hj : dik ≤ dij + djk) :
    f ((dij + dik - djk) / 2) + f ((dij + djk - dik) / 2) = slope * dij := by
  rw [hf _ (div_nonneg (sub_nonneg.mpr hi) zero_le_two), hf _ (div_nonneg (sub_nonneg.mpr hj) zero_le_two),
    ← add_mul, rotation_cost_sum, mul_comm]

end GTE
