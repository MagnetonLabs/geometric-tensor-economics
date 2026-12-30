module

public import Directed
import Mathlib.Tactic.NormNum
import Mathlib.Tactic.Ring

/-!
# Finite information partitions and forecasting value

A deterministic map from a rich history to its coarsening may have fibers of
different sizes. Derive the induced laws from the weights on rich histories.
Compare oracle information, oracle quadratic risk, and arbitrary fitted forecasts.
-/

@[expose] public section
noncomputable section
namespace GTE.InformationValue
open GTE.Directed

variable {X C Y : Type*} [Fintype X] [Fintype C] [DecidableEq C] [Fintype Y]

/-- Probability of the coarse history c, induced by the rich-history law w. -/
def mass (g : X → C) (w : X → ℝ) (c : C) : ℝ :=
  ∑ x : {x // g x = c}, w x

/-- Conditional weights inside a coarse history. -/
def inside (g : X → C) (w : X → ℝ) (c : C) (x : {x // g x = c}) : ℝ :=
  w x / mass g w c

/-- Conditional outcome laws after observing only the coarse history. -/
def reduced (g : X → C) (w : X → ℝ) (p : X → Y → ℝ) (c : C) : Y → ℝ :=
  mixture (inside g w c) (fun x => p x)

/-- The conditional mutual information left within coarse histories. -/
def residualInfo (g : X → C) (w : X → ℝ) (p : X → Y → ℝ) : ℝ :=
  ∑ c, mass g w c * sourceGain (inside g w c) (fun x => p x)

section Partition

variable {g : X → C} {w : X → ℝ} {p : X → Y → ℝ}

theorem mass_law (hg : Function.Surjective g) (hw : IsLaw w) : IsLaw (mass g w) := by
  constructor
  · intro c
    obtain ⟨x, hx⟩ := hg c
    exact Finset.sum_pos (fun i _ => hw.pos i) ⟨⟨x,hx⟩, Finset.mem_univ _⟩
  · exact (Fintype.sum_fiberwise g w).trans hw.mass

theorem inside_law (hg : Function.Surjective g) (hw : IsLaw w) (c : C) :
    IsLaw (inside g w c) := by
  have hm := (mass_law hg hw).pos c
  constructor
  · intro x
    exact div_pos (hw.pos x) hm
  · simp only [inside, div_eq_mul_inv, ← Finset.sum_mul]
    exact mul_inv_cancel₀ hm.ne'

theorem reduced_law (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) (c : C) : IsLaw (reduced g w p c) :=
  mixture_law (inside_law hg hw c) (fun x => hp x)

/-- Split any expectation over the actual fibers of g. -/
theorem disintegrate (hg : Function.Surjective g) (hw : IsLaw w) (f : C → X → ℝ) :
    (∑ x, w x * f (g x) x) =
      ∑ c, mass g w c * ∑ x : {x // g x = c}, inside g w c x * f c x := by
  rw [← Fintype.sum_fiberwise g (fun x => w x * f (g x) x)]
  apply Finset.sum_congr rfl
  intro c _
  rw [Finset.mul_sum]
  apply Finset.sum_congr rfl
  intro x _
  rw [x.property, ← mul_assoc, inside, mul_div_cancel₀ _ ((mass_law hg hw).pos c).ne']

omit [Fintype Y] in
theorem same_marginal (hg : Function.Surjective g) (hw : IsLaw w) (p : X → Y → ℝ) :
    mixture (mass g w) (reduced g w p) = mixture w p := by
  funext y
  exact (disintegrate hg hw (fun _ x => p x y)).symm

/-- On the joint law w(x) p(y | x), I(Y;X) = I(Y;g(X)) + I(Y;X | g(X)). -/
theorem information_chain (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) :
    sourceGain w p = sourceGain (mass g w) (reduced g w p) + residualInfo g w p := by
  unfold sourceGain averageKL residualInfo
  rw [same_marginal hg hw, ← Finset.sum_add_distrib,
      disintegrate hg hw (fun _ x => kl (p x) (mixture w p))]
  apply Finset.sum_congr rfl
  intro c _
  rw [← mul_add, add_comm]
  exact congrArg (fun z => mass g w c * z)
    (reduced_model_decomposition (inside_law hg hw c)
      (fun x => hp x) (mixture_law hw hp))

theorem residual_nonneg (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) : 0 ≤ residualInfo g w p :=
  Finset.sum_nonneg fun c _ => mul_nonneg ((mass_law hg hw).pos c).le
    (source_gain_nonneg (inside_law hg hw c) (fun x => hp x))

/-- Data processing for the coarsening g. -/
theorem data_processing (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) :
    sourceGain (mass g w) (reduced g w p) ≤ sourceGain w p := by
  rw [information_chain hg hw hp]
  exact le_add_of_nonneg_right (residual_nonneg hg hw hp)

theorem information_eq_iff (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) :
    sourceGain w p = sourceGain (mass g w) (reduced g w p) ↔
    ∀ x, p x = reduced g w p (g x) := by
  rw [information_chain hg hw hp, add_eq_left]
  unfold residualInfo
  rw [Finset.sum_eq_zero_iff_of_nonneg (fun c _ =>
    mul_nonneg ((mass_law hg hw).pos c).le
      (source_gain_nonneg (inside_law hg hw c) (fun x => hp x)))]
  constructor
  · intro h x
    have hz := (mul_eq_zero.mp (h (g x) (Finset.mem_univ _))).resolve_left
      ((mass_law hg hw).pos (g x)).ne'
    exact (source_gain_eq_zero_iff (inside_law hg hw (g x))
      (fun u => hp u)).mp hz ⟨x,rfl⟩
  · intro h c _
    apply mul_eq_zero_of_right
    apply (source_gain_eq_zero_iff (inside_law hg hw c) (fun u => hp u)).mpr
    intro x
    change p x = reduced g w p c
    exact (h x).trans (congrArg (reduced g w p) x.property)

/-- Sufficiency can also be checked without computing the reduced law. -/
theorem information_eq_iff_constant (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) :
    sourceGain w p = sourceGain (mass g w) (reduced g w p) ↔
      ∀ x x', g x = g x' → p x = p x' := by
  rw [information_eq_iff hg hw hp]
  constructor
  · intro h x z he
    rw [h x, h z, he]
  · intro h x
    funext y
    have hs : ∀ z : {z // g z = g x}, p z y = p x y :=
      fun z => congrFun (h z x z.property) y
    simp only [reduced, mixture, hs, ← Finset.sum_mul, (inside_law hg hw (g x)).mass, one_mul]

end Partition

section Quadratic

/-- Conditional payoff mean at each history. -/
def prediction (p : X → Y → ℝ) (v : Y → ℝ) (x : X) : ℝ := ∑ y, p x y * v y

/-- Expected squared error over histories and outcomes, in payoff units squared. -/
def quadratic (w : X → ℝ) (p : X → Y → ℝ) (v : Y → ℝ) (f : X → ℝ) : ℝ :=
  ∑ x, w x * risk (p x) v (fun _ => f x)

variable {g : X → C} {w : X → ℝ} {p : X → Y → ℝ}

omit [Fintype C] in
theorem coarse_prediction (g : X → C) (w : X → ℝ) (p : X → Y → ℝ) (v : Y → ℝ) (c : C) :
    prediction (reduced g w p) v c =
      ∑ x : {x // g x = c}, inside g w c x * prediction p v x := by
  unfold prediction reduced mixture
  simp only [Finset.sum_mul, Finset.mul_sum, mul_assoc]
  rw [Finset.sum_comm]

/-- A forecast computed from g(x) alone has identical risk on either sample space. -/
theorem lift_quadratic (hg : Function.Surjective g) (hw : IsLaw w)
    (p : X → Y → ℝ) (v : Y → ℝ) (q : C → ℝ) :
    quadratic w p v (q ∘ g) = quadratic (mass g w) (reduced g w p) v q := by
  unfold quadratic
  simp only [Function.comp_apply]
  rw [disintegrate hg hw (fun c x => risk (p x) v (fun _ => q c))]
  apply Finset.sum_congr rfl
  intro c _
  congr 1
  unfold risk reduced mixture
  simp only [Finset.sum_mul, Finset.mul_sum, mul_assoc]
  rw [Finset.sum_comm]

private theorem cell_gap {u : Y → ℝ} (hu : IsLaw u) (v : Y → ℝ) (a : ℝ) :
    risk u v (fun _ => a) - risk u v (fun _ => ∑ y, u y * v y) =
      ((∑ y, u y * v y) - a)^2 := by
  let m := ∑ y, u y * v y
  change risk u v (fun _ => a) - risk u v (fun _ => m) = (m-a)^2
  unfold risk
  rw [← Finset.sum_sub_distrib]
  calc
    _ = ∑ y, (u y * v y * (2 * (m-a)) + u y * (a^2-m^2)) := by
      apply Finset.sum_congr rfl
      intro y _
      ring
    _ = _ := by
      rw [Finset.sum_add_distrib, ← Finset.sum_mul, ← Finset.sum_mul, hu.mass]
      change m * (2 * (m-a)) + 1 * (a^2-m^2) = _
      ring

/-- Exact excess squared risk of any predictor relative to the conditional mean. -/
theorem excess_quadratic (hp : ∀ x, IsLaw (p x)) (w : X → ℝ) (v : Y → ℝ) (f : X → ℝ) :
    quadratic w p v f - quadratic w p v (prediction p v) = risk w (prediction p v) f := by
  unfold quadratic
  rw [← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro x _
  rw [← mul_sub]
  exact congrArg (fun z => w x * z) (cell_gap (hp x) v (f x))

theorem risk_nonneg (hw : IsLaw w) (u v : X → ℝ) : 0 ≤ risk w u v :=
  Finset.sum_nonneg fun x _ => mul_nonneg (hw.pos x).le (sq_nonneg _)

theorem risk_zero_iff (hw : IsLaw w) (u v : X → ℝ) :
    risk w u v = 0 ↔ ∀ x, u x = v x := by
  unfold risk
  rw [Finset.sum_eq_zero_iff_of_nonneg (fun x _ => mul_nonneg (hw.pos x).le (sq_nonneg _))]
  constructor
  · intro h x
    exact sub_eq_zero.mp (sq_eq_zero_iff.mp
      ((mul_eq_zero.mp (h x (Finset.mem_univ _))).resolve_left (hw.pos x).ne'))
  · intro h x _
    simp [h x]

theorem prediction_optimal (hw : IsLaw w) (hp : ∀ x, IsLaw (p x))
    (v : Y → ℝ) (f : X → ℝ) :
    quadratic w p v (prediction p v) ≤ quadratic w p v f := by
  rw [← sub_nonneg, excess_quadratic hp]
  exact risk_nonneg hw _ _

theorem prediction_unique (hw : IsLaw w) (hp : ∀ x, IsLaw (p x))
    (v : Y → ℝ) (f : X → ℝ) :
    quadratic w p v f = quadratic w p v (prediction p v) ↔ f = prediction p v := by
  rw [← sub_eq_zero, excess_quadratic hp, risk_zero_iff hw]
  exact ⟨fun h => (funext h).symm, fun h x => congrFun h.symm x⟩

/-- Minimal population squared risk using the given conditional laws. -/
def oracle (w : X → ℝ) (p : X → Y → ℝ) (v : Y → ℝ) : ℝ :=
  quadratic w p v (prediction p v)

/-- The MSE gain of refinement is exactly the average squared change in the mean. -/
theorem refinement_value (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) (v : Y → ℝ) :
    oracle (mass g w) (reduced g w p) v - oracle w p v =
      risk w (prediction p v) (prediction (reduced g w p) v ∘ g) := by
  unfold oracle
  rw [← lift_quadratic hg hw, excess_quadratic hp]

theorem refinement_le (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) (v : Y → ℝ) :
    oracle w p v ≤ oracle (mass g w) (reduced g w p) v := by
  rw [← sub_nonneg, refinement_value hg hw hp]
  exact risk_nonneg hw _ _

theorem refinement_eq_iff (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) (v : Y → ℝ) :
    oracle (mass g w) (reduced g w p) v = oracle w p v ↔
      ∀ x, prediction p v x = prediction (reduced g w p) v (g x) := by
  rw [← sub_eq_zero, refinement_value hg hw hp, risk_zero_iff hw]
  rfl

theorem strict_refinement_iff (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) (v : Y → ℝ) :
    oracle w p v < oracle (mass g w) (reduced g w p) v ↔
      ∃ x, prediction p v x ≠ prediction (reduced g w p) v (g x) := by
  rw [lt_iff_le_and_ne, and_iff_right (refinement_le hg hw hp v), ne_comm,
    Ne, refinement_eq_iff hg hw hp, not_forall]

/-- Each fitted predictor contributes its total excess risk, including approximation
and estimation error. The last term can outweigh the value of refinement. -/
theorem fitted_quadratic_gain (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) (v : Y → ℝ) (q : C → ℝ) (r : X → ℝ) :
    quadratic (mass g w) (reduced g w p) v q - quadratic w p v r =
      risk w (prediction p v) (prediction (reduced g w p) v ∘ g) +
      risk (mass g w) (prediction (reduced g w p) v) q - risk w (prediction p v) r := by
  rw [← refinement_value hg hw hp, ← excess_quadratic (reduced_law hg hw hp),
    ← excess_quadratic hp]
  unfold oracle
  ring

/-- Equality of information is equivalent to equality of oracle risk for every
payoff. Testing a single numeric payoff imposes a weaker condition. -/
theorem information_eq_iff_all_payoffs (hg : Function.Surjective g) (hw : IsLaw w)
    (hp : ∀ x, IsLaw (p x)) :
    sourceGain w p = sourceGain (mass g w) (reduced g w p) ↔
      ∀ v, oracle (mass g w) (reduced g w p) v = oracle w p v := by
  classical
  rw [information_eq_iff hg hw hp]
  constructor
  · intro h v
    apply (refinement_eq_iff hg hw hp v).mpr
    intro x
    simp only [prediction, h x]
  · intro h x
    funext y
    let v : Y → ℝ := fun z => if z = y then 1 else 0
    have he := (refinement_eq_iff hg hw hp v).mp (h v) x
    simpa [prediction, v] using he

end Quadratic

section Example

/-- Two laws on a flat outcome and symmetric moves, with different flat probabilities. -/
def symmetric (x : Bool) (y : Option Bool) : ℝ :=
  if x then 1/3 else if y.isSome then 1/4 else 1/2

def move : Option Bool → ℝ
  | none => 0
  | some false => -1
  | some true => 1

/-- A source can improve the predictive distribution and still be worthless
for predicting the conditional mean of a nonconstant signed price move. -/
theorem information_without_mean_gain :
    let w := coin (1/2)
    let g : Bool → Unit := fun _ => ()
    sourceGain (mass g w) (reduced g w symmetric) < sourceGain w symmetric ∧
    oracle (mass g w) (reduced g w symmetric) move = oracle w symmetric move := by
  let w := coin (1/2)
  let g : Bool → Unit := fun _ => ()
  have hg : Function.Surjective g := fun _ => ⟨true, rfl⟩
  have hw : IsLaw w := coin_law (by norm_num) (by norm_num)
  have hp : ∀ x, IsLaw (symmetric x) := by
    intro x
    constructor
    · intro y
      cases x <;> cases y <;> norm_num [symmetric]
    · cases x <;> norm_num [Fintype.sum_option, Fintype.sum_bool, symmetric]
  constructor
  · apply lt_of_le_of_ne (data_processing hg hw hp)
    intro he
    have h := (information_eq_iff_constant hg hw hp).mp he.symm true false rfl
    have hf := congrFun h none
    norm_num [symmetric] at hf
  · have zero : ∀ x, prediction symmetric move x = 0 := by
      intro x
      cases x <;> norm_num [prediction, Fintype.sum_option, Fintype.sum_bool, symmetric, move]
    apply (refinement_eq_iff hg hw hp move).mpr
    intro x
    simp only [coarse_prediction, zero, mul_zero, Finset.sum_const_zero]

end Example

end GTE.InformationValue
