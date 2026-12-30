module

public import Mathlib.Analysis.SpecialFunctions.Log.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.NormNum
import Mathlib.Tactic.Ring

/-!
# Directed predictive information on finite supports

Fix a forecast horizon and a target's observed history. The context refines
that history by a source signal. All laws below are strictly positive on
their declared support. The population arguments use natural logarithms.
-/

@[expose] public section
noncomputable section
namespace GTE.Directed

variable {Y C : Type*} [Fintype Y] [Fintype C]

/-- A probability law on a finite support, with no zero probabilities. -/
structure IsLaw (p : Y → ℝ) : Prop where
  pos : ∀ i, 0 < p i
  mass : ∑ i, p i = 1

/-- KL divergence D(p ‖ q) in nats. Observations follow p, and q is the reference. -/
def kl (p q : Y → ℝ) : ℝ := ∑ i, p i * Real.log (p i / q i)

/-- Expected negative log probability under p of predictions from q. -/
def logLoss (p q : Y → ℝ) : ℝ := ∑ i, p i * (-Real.log (q i))

section Divergence

variable {p q r : Y → ℝ}

theorem kl_eq_gain (hp : IsLaw p) (hq : IsLaw q) :
    kl p q = logLoss p q - logLoss p p := by
  rw [kl, logLoss, logLoss, ← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro i _
  rw [Real.log_div (hp.pos i).ne' (hq.pos i).ne']
  ring

/-- A fitted forecast r incurs a regret term absent from the oracle gain. -/
theorem fitted_gain (hp : IsLaw p) (hq : IsLaw q) (hr : IsLaw r) :
    logLoss p q - logLoss p r = kl p q - kl p r := by
  rw [kl_eq_gain hp hq, kl_eq_gain hp hr]
  ring

private theorem tangent_strict {a b : ℝ} (ha : 0 < a) (hb : 0 < b) (h : a ≠ b) :
    a - b < a * Real.log (a / b) := by
  have ht := Real.log_lt_sub_one_of_pos (div_pos hb ha)
    (mt (div_eq_one_iff_eq ha.ne').mp h.symm)
  have hm := mul_lt_mul_of_pos_left ht ha
  rw [mul_sub, mul_div_cancel₀ b ha.ne', Real.log_div hb.ne' ha.ne'] at hm
  rw [Real.log_div ha.ne' hb.ne']
  linarith

private theorem tangent {a b : ℝ} (ha : 0 < a) (hb : 0 < b) :
    a - b ≤ a * Real.log (a / b) := by
  by_cases h : a = b
  · simp [h]
  exact (tangent_strict ha hb h).le

theorem kl_nonneg (hp : IsLaw p) (hq : IsLaw q) : 0 ≤ kl p q := by
  calc
    0 = ∑ i, (p i - q i) := by rw [Finset.sum_sub_distrib, hp.mass, hq.mass, sub_self]
    _ ≤ kl p q := Finset.sum_le_sum fun i _ => tangent (hp.pos i) (hq.pos i)

theorem kl_eq_zero_iff (hp : IsLaw p) (hq : IsLaw q) : kl p q = 0 ↔ p = q := by
  constructor
  · intro hz
    funext i
    by_contra hne
    have hlt : ∑ j, (p j - q j) < kl p q :=
      Finset.sum_lt_sum (fun j _ => tangent (hp.pos j) (hq.pos j))
        ⟨i, Finset.mem_univ i, tangent_strict (hp.pos i) (hq.pos i) hne⟩
    rw [Finset.sum_sub_distrib, hp.mass, hq.mass, sub_self, hz] at hlt
    exact (lt_irrefl 0) hlt
  · rintro rfl
    simp [kl]

/-- The term left over in a three-law comparison has no fixed sign. -/
theorem kl_three_laws (hp : IsLaw p) (hq : IsLaw q) (hr : IsLaw r) :
    kl p r - kl p q - kl q r =
    ∑ i, (p i - q i) * Real.log (q i / r i) := by
  unfold kl
  rw [← Finset.sum_sub_distrib, ← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro i _
  rw [Real.log_div (hp.pos i).ne' (hr.pos i).ne', Real.log_div (hp.pos i).ne' (hq.pos i).ne',
    Real.log_div (hq.pos i).ne' (hr.pos i).ne']
  ring

end Divergence

/-- Two states suffice to exhibit the distinction between divergence and distance. -/
def coin (a : ℝ) (b : Bool) : ℝ := if b then a else 1 - a

theorem coin_law {a : ℝ} (ha : 0 < a) (hb : a < 1) : IsLaw (coin a) := by
  constructor
  · intro b
    cases b
    · exact sub_pos.mpr hb
    · exact ha
  · simp [coin]

theorem kl_triangle_fails :
    kl (coin (3/4)) (coin (1/2)) + kl (coin (1/2)) (coin (1/4)) <
      kl (coin (3/4)) (coin (1/4)) := by
  have h := kl_three_laws (coin_law (a := 3/4) (by norm_num) (by norm_num))
    (coin_law (a := 1/2) (by norm_num) (by norm_num))
    (coin_law (a := 1/4) (by norm_num) (by norm_num))
  have hpos : 0 < ∑ i, (coin (3/4) i - coin (1/2) i) *
      Real.log (coin (1/2) i / coin (1/4) i) := by
    rw [Fintype.sum_bool]
    apply add_pos
    · exact mul_pos (by norm_num [coin]) (Real.log_pos (by norm_num [coin]))
    · exact mul_pos_of_neg_of_neg (by norm_num [coin])
        (Real.log_neg (by norm_num [coin]) (by norm_num [coin]))
  linarith

theorem kl_asymmetric : kl (coin (1/7)) (coin (4/7)) < kl (coin (4/7)) (coin (1/7)) := by
  simp only [kl, Fintype.sum_bool, coin, ite_true, Bool.false_eq_true, ite_false]
  rw [show (1/7 : ℝ) / (4/7) = ((2 : ℝ)^2)⁻¹ by norm_num,
    show (1 - 1/7 : ℝ) / (1 - 4/7) = 2 by norm_num,
    show (4/7 : ℝ) / (1/7) = (2 : ℝ)^2 by norm_num,
    show (1 - 4/7 : ℝ) / (1 - 1/7) = (2 : ℝ)⁻¹ by norm_num,
    Real.log_inv, Real.log_pow, Real.log_inv]
  norm_num
  linarith [Real.log_pos (show (1 : ℝ) < 2 by norm_num)]

section Context

/-- For a fixed target history, w gives the conditional probabilities of source
contexts. Averaging their future laws p gives the target-only law. -/
def mixture (w : C → ℝ) (p : C → Y → ℝ) (y : Y) : ℝ := ∑ c, w c * p c y

/-- Expected divergence from context-specific laws to a shared forecast q. -/
def averageKL (w : C → ℝ) (p : C → Y → ℝ) (q : Y → ℝ) : ℝ :=
  ∑ c, w c * kl (p c) q

/-- Population information supplied by the source at this target history. -/
def sourceGain (w : C → ℝ) (p : C → Y → ℝ) : ℝ :=
  averageKL w p (mixture w p)

variable {w : C → ℝ} {p : C → Y → ℝ} {q : Y → ℝ}

theorem mixture_law (hw : IsLaw w) (hp : ∀ c, IsLaw (p c)) :
    IsLaw (mixture w p) := by
  constructor
  · intro y
    have h : 0 < ∑ c, w c := by rw [hw.mass]; exact zero_lt_one
    obtain ⟨c, hc, _⟩ := (Finset.sum_pos_iff_of_nonneg fun i _ => (hw.pos i).le).mp h
    exact Finset.sum_pos (fun i _ => mul_pos (hw.pos i) ((hp i).pos y)) ⟨c, hc⟩
  · unfold mixture
    rw [Finset.sum_comm]
    simp only [← Finset.mul_sum, fun i => (hp i).mass, mul_one, hw.mass]

theorem source_gain_eq_loss_reduction (hw : IsLaw w) (hp : ∀ c, IsLaw (p c)) :
    sourceGain w p = ∑ c, w c * (logLoss (p c) (mixture w p) - logLoss (p c) (p c)) := by
  apply Finset.sum_congr rfl
  intro c _
  rw [kl_eq_gain (hp c) (mixture_law hw hp)]

theorem source_gain_nonneg (hw : IsLaw w) (hp : ∀ c, IsLaw (p c)) :
    0 ≤ sourceGain w p :=
  Finset.sum_nonneg fun c _ =>
    mul_nonneg (hw.pos c).le (kl_nonneg (hp c) (mixture_law hw hp))

theorem source_gain_eq_zero_iff (hw : IsLaw w) (hp : ∀ c, IsLaw (p c)) :
    sourceGain w p = 0 ↔ ∀ c, p c = mixture w p := by
  have hq := mixture_law hw hp
  unfold sourceGain averageKL
  rw [Finset.sum_eq_zero_iff_of_nonneg (fun c _ =>
    mul_nonneg (hw.pos c).le (kl_nonneg (hp c) hq))]
  constructor
  · intro h c
    have hz := h c (Finset.mem_univ c)
    exact (kl_eq_zero_iff (hp c) hq).mp ((mul_eq_zero.mp hz).resolve_left (hw.pos c).ne')
  · intro h c _
    rw [(kl_eq_zero_iff (hp c) hq).mpr (h c), mul_zero]

/-- A misspecified target-only model inflates the apparent source gain by its
own divergence from the correct reduced law. -/
theorem reduced_model_decomposition (hw : IsLaw w) (hp : ∀ c, IsLaw (p c))
    (hq : IsLaw q) :
    averageKL w p q = sourceGain w p + kl (mixture w p) q := by
  have hm := mixture_law hw hp
  apply sub_eq_iff_eq_add'.mp
  calc
    averageKL w p q - sourceGain w p =
        ∑ c, w c * (∑ i, p c i * Real.log (mixture w p i / q i)) := by
      unfold sourceGain averageKL
      rw [← Finset.sum_sub_distrib]
      apply Finset.sum_congr rfl
      intro c _
      rw [← mul_sub, kl, kl, ← Finset.sum_sub_distrib]
      congr 1
      apply Finset.sum_congr rfl
      intro i _
      rw [Real.log_div ((hp c).pos i).ne' (hq.pos i).ne',
        Real.log_div ((hp c).pos i).ne' (hm.pos i).ne',
        Real.log_div (hm.pos i).ne' (hq.pos i).ne']
      ring
    _ = kl (mixture w p) q := by
      simp only [Finset.mul_sum, ← mul_assoc]
      rw [Finset.sum_comm]
      simp only [← Finset.sum_mul, kl, mixture]

/-- The expected score of two arbitrary forecasts contains two model errors
in addition to the information supplied by the source. -/
theorem fitted_source_gain (hw : IsLaw w) (hp : ∀ c, IsLaw (p c))
    (hq : IsLaw q) {r : C → Y → ℝ} (hr : ∀ c, IsLaw (r c)) :
    ∑ c, w c * (logLoss (p c) q - logLoss (p c) (r c)) =
      sourceGain w p + kl (mixture w p) q - ∑ c, w c * kl (p c) (r c) := by
  rw [← reduced_model_decomposition hw hp hq, averageKL, ← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro c _
  rw [fitted_gain (hp c) hq (hr c), mul_sub]

theorem constant_source_gain (hw : IsLaw w) (hq : IsLaw q) :
    sourceGain w (fun _ => q) = 0 := by
  apply (source_gain_eq_zero_iff hw (fun _ => hq)).mpr
  intro _
  funext y
  simp only [mixture, ← Finset.sum_mul, hw.mass, one_mul]

/-- A weaker comparator can lose to the rich forecast even when the source
conveys zero information. Here the true law is the same in every context. -/
theorem spurious_gain (hw : IsLaw w) {r : Y → ℝ} (hr : IsLaw r)
    (hq : IsLaw q) (hne : r ≠ q) :
    sourceGain w (fun _ => r) = 0 ∧
    0 < ∑ c, w c * (logLoss r q - logLoss r r) := by
  refine ⟨constant_source_gain hw hr, ?_⟩
  rw [← Finset.sum_mul, hw.mass, one_mul, ← kl_eq_gain hr hq]
  exact lt_of_le_of_ne (kl_nonneg hr hq) (Ne.symm (mt (kl_eq_zero_iff hr hq).mp hne))

end Context

section TargetHistory

variable {H : Type*} [Fintype H]

/-- Average over target histories h with weights μ. The conditional source
weights w and outcome laws p can both vary with h. -/
def directedInfo (μ : H → ℝ) (w : H → C → ℝ) (p : H → C → Y → ℝ) : ℝ :=
  ∑ h, μ h * sourceGain (w h) (p h)

variable {μ : H → ℝ} {w : H → C → ℝ} {p : H → C → Y → ℝ}

theorem directed_nonneg (hμ : IsLaw μ) (hw : ∀ h, IsLaw (w h))
    (hp : ∀ h c, IsLaw (p h c)) :
    0 ≤ directedInfo μ w p :=
  Finset.sum_nonneg fun h _ =>
    mul_nonneg (hμ.pos h).le (source_gain_nonneg (hw h) (hp h))

theorem directed_eq_zero_iff (hμ : IsLaw μ) (hw : ∀ h, IsLaw (w h))
    (hp : ∀ h c, IsLaw (p h c)) :
    directedInfo μ w p = 0 ↔ ∀ h c, p h c = mixture (w h) (p h) := by
  unfold directedInfo
  rw [Finset.sum_eq_zero_iff_of_nonneg (fun h _ =>
    mul_nonneg (hμ.pos h).le (source_gain_nonneg (hw h) (hp h)))]
  constructor
  · intro hz h
    have he := hz h (Finset.mem_univ h)
    exact (source_gain_eq_zero_iff (hw h) (hp h)).mp
      ((mul_eq_zero.mp he).resolve_left (hμ.pos h).ne')
  · intro hm h _
    rw [(source_gain_eq_zero_iff (hw h) (hp h)).mpr (hm h), mul_zero]

end TargetHistory

section Prediction

omit [Fintype Y] in
/-- Adding a deterministic tensor encoding of the same inputs preserves the
set of prediction vectors attainable by unrestricted functions. The codomain
can be a point forecast or an entire probability vector. -/
theorem deterministic_encoding {A B T : Type*} (x : Y → A) (g : A → B) (z : Y → T) :
    (∃ f : A × B → T, ∀ i, f (x i, g (x i)) = z i) ↔
    (∃ f : A → T, ∀ i, f (x i) = z i) := by
  constructor
  · rintro ⟨f, hf⟩
    exact ⟨fun a => f (a, g a), hf⟩
  · rintro ⟨f, hf⟩
    exact ⟨fun ab => f ab.1, hf⟩

/-- Weighted quadratic loss over observations. Normalize the weights to
sum to one for a mean instead of an unnormalized total. -/
def risk (w y f : Y → ℝ) : ℝ := ∑ i, w i * (y i - f i)^2

variable (w y f u : Y → ℝ)

/-- A forecast increment must also pay for its own squared magnitude. -/
theorem incremental_identity :
    risk w y f - risk w y (f + u) =
    2 * (∑ i, w i * u i * (y i - f i)) - ∑ i, w i * (u i)^2 := by
  unfold risk
  rw [← Finset.sum_sub_distrib, Finset.mul_sum, ← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro i _
  rw [Pi.add_apply]
  ring

theorem improves_iff :
    risk w y (f + u) < risk w y f ↔
    ∑ i, w i * (u i)^2 < 2 * (∑ i, w i * u i * (y i - f i)) := by
  rw [← sub_pos, incremental_identity, sub_pos]

theorem orthogonal_cannot_improve (hw : ∀ i, 0 ≤ w i)
    (ho : ∑ i, w i * u i * (y i - f i) = 0) :
    risk w y f ≤ risk w y (f + u) := by
  apply le_of_not_gt
  rw [improves_iff, ho, mul_zero]
  exact not_lt_of_ge (Finset.sum_nonneg fun i _ => mul_nonneg (hw i) (sq_nonneg _))

/-- An added feature z reproduced exactly by an affine combination of the
controls x makes no change after that combination is removed, at any scale. -/
theorem affine_duplicate (x : Y → C → ℝ) (a : C → ℝ) (b β : ℝ) (z : Y → ℝ)
    (h : ∀ i, z i = b + ∑ j, x i j * a j) :
    risk w y (fun i => f i + β * (z i - (b + ∑ j, x i j * a j))) = risk w y f := by
  simp [h]

end Prediction

section Execution

/-- Proceeds minus outlay for a simultaneous sale and purchase, with per-side
charges and a reserve in the same quote currency. -/
def routeNet (buy sell buyFee sellFee reserve : ℝ) : ℝ :=
  sell * (1 - sellFee) - buy * (1 + buyFee) - reserve

/-- Depth can only worsen the two average prices relative to the respective
best levels. Under those bounds an uncrossed adjusted top cannot earn money. -/
theorem no_positive_route {qty ask bid buy sell buyFee sellFee reserve : ℝ}
    (hq : 0 ≤ qty) (hb : qty * ask ≤ buy) (hs : sell ≤ qty * bid)
    (hbf : 0 ≤ buyFee) (hsf : sellFee ≤ 1) (hreserve : 0 ≤ reserve)
    (htop : bid * (1 - sellFee) ≤ ask * (1 + buyFee)) :
    routeNet buy sell buyFee sellFee reserve ≤ 0 := by
  have h1 := mul_le_mul_of_nonneg_right hs (sub_nonneg.mpr hsf)
  have h2 := mul_le_mul_of_nonneg_right hb (add_nonneg zero_le_one hbf)
  have h3 := mul_le_mul_of_nonneg_left htop hq
  rw [← mul_assoc, ← mul_assoc] at h3
  unfold routeNet
  linarith

omit [Fintype Y] in
/-- Each long buys half the same initial capital and sells the resulting units.
The fee multiplies the entry plus the exit notional, including drift. -/
theorem half_notional_fees (s : Finset Y) (ret : Y → ℝ) (k : ℝ) :
    ∑ i ∈ s, k * (1/2 + (1 + ret i)/2) =
      k * (s.card + ∑ i ∈ s, ret i / 2) := by
  rw [← Finset.mul_sum]
  congr 1
  calc
    _ = ∑ i ∈ s, (1 + ret i / 2) := by
      apply Finset.sum_congr rfl
      intro i _
      ring
    _ = _ := by simp [Finset.sum_add_distrib]

end Execution

end GTE.Directed
