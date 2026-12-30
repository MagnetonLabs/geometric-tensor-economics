# A testable pricing target for GTE-ADE V2

## What has an observable answer?

A dealer quotes a log price for a future benchmark at time $t+h$ under quadratic benchmark error. The dealer's history $\mathcal F_t$ consists of depth, trades and clock information received by local time $t$. The optimal log quote is the conditional mean of the future log benchmark. Subtracting the present mark gives the return forecast. This decision has a stated loss and horizon, without presuming a competitive equilibrium or an executable fill.

For venue $j$ let $m_{j,t}=10^4\log((b_{j,t}+a_{j,t})/2)$ from the latest admissible book. Label the venues 0 Coinbase, 1 Kraken and 2 Bitstamp. Let $m_t=\operatorname{median}_j m_{j,t}$. At horizons 1, 5 and 30 seconds set

$$
Y_{t,h}=m_{t+h}-m_t,\quad
\mu_{t,h}=\mathbb E[Y_{t,h}\mid \mathcal F_t],\quad
\widehat P_{t+h}=\exp((m_t+\widehat\mu_{t,h})/10^4).
$$

The exponentiated quote minimizes squared log error. Jensen's inequality generally separates it from a conditional arithmetic price mean. With a finite second moment, expanding the conditional squared loss about $\mu$ gives the conditional variance plus $(q-\mu)^2$. Hence the unique optimizer is $\mu$ up to null sets. On records with future missingness, the implemented loss estimates the observable-pair version. Informative missingness can change the optimizer.

One interpretation posits latent value $v_t$, venue basis $\beta_{j,t}$ and noise $\epsilon_{j,t}$ in $m_{j,t}=v_t+\beta_{j,t}+\epsilon_{j,t}$. If at least two quotes are within $r$ of $v_t$, so is the median, since at most one quote can lie above or below this interval. The hypothesis needs outside evidence. Adding a common adapted process to $v$ and subtracting it from each basis gives exactly the same panel. Thus the records cannot identify unrestricted fundamental value. A scalar random-walk Kalman estimate below supplies a separate model-based proxy.

## Clock and ordinary information

The [protocol](../experiments/v2-protocol.md) fixes splits and decisions. [Replay](v2-replay.md) qualifies arrivals at each quarter second. A prediction row uses the four intervals ending at an integer second. A gap, stale or absent venue, or exchange stamp more than two seconds from the current local wall clock invalidates a mark. The next forecast needs six consecutive valid marks for five return lags. An outcome needs a valid path to its end. Each recording starts afresh. No sequence number is inferred from the file ordinal.

For each venue, measure depth $D$ as total bid and ask BTC in the first five levels on each side. Write $B_k,A_k$ for cumulative sizes on the first $k$ levels and $U_k=(B_k-A_k)/(B_k+A_k)$. Over one second aggregate quote order-flow imbalance $F$ as in [replay](v2-replay.md), aggressive buy and sell quantities $Q^+,Q^-$, counts of trades and quote messages and absolute midquote variation. Define

$$
x_j=(F_j+Q^+_j-Q^-_j)/D_j,\quad
S_j=1+\mathbf 1\{x_j>0.1\}-\mathbf 1\{x_j<-0.1\},\quad
Z_j=3\mathbf1\{U_{5,j}\ge0\}+1+\operatorname{sgn}(m_{j,t}-m_{j,t-1}).
$$

A trade can appear in both flow measures. Their sum is a pressure score with fixed weights. The ordinary matrix receives $S,Z,\operatorname{asinh}(x)$, both trade quantities, $F$, counts, variation, $U_1,U_5,U_{10}$, log top and five-level depths, spread in bp, age, local receipt minus provider stamp, deviation from median, five recent one-second returns per venue, and side-specific means and standard deviations of distances from the midquote (queue-size weights, first ten levels). Timestamp offsets mix network delay, batching and clock error.

## Directed predictive laws

For target $j$ use the other two venues $a<b$ and the sign $Y^j=1+\operatorname{sgn}(m_{j,t+h}-m_{j,t})$. At decision $t$ in a fold ending training at $T$ count only complete training examples $s+h<\min(t,T)$. The four-way count array has dimensions $6\times3\times3\times3$ in the order $(Z_j,S_a,S_b,Y^j)$. Add $1/2$ to every joint cell. Never add a second prior after marginalization. For the observed states $(z,u,v)$, normalize the relevant slices over outcome $y$ to get

$$
p_0(y\mid z),\quad p_a(y\mid z,u),\quad p_b(y\mid z,v),\quad p_{ab}(y\mid z,u,v).
$$

Freeze the training laws for each validation fold. Re-estimate once on development and freeze for the final session. Histories and source states continue to vary by decision. Define the local predictive divergence in nats

$$
D_{a\to j}(t,h)=\sum_y p_a(y\mid z,u)\log\frac{p_a(y\mid z,u)}{p_0(y\mid z)}.
$$

For finite positive laws $\log x\le x-1$ applied to $p_0/p_a$ proves nonnegativity with equality exactly when the laws coincide. Averaging under the same fitted joint distribution gives $I(Y^j; S_a\mid Z_j)$ by definition. This finite-state transfer-entropy construction uses a compressed context. The average over observed test contexts has different weights. Evaluate the separate signed quantity $\log p_a(Y^j)-\log p_0(Y^j)$ on future observations. It can be negative because fitted laws can be wrong. Conditioning on a coarsened history can make a source look informative merely by revealing omitted target history or a common shock.

## Geometry and the tensor contribution

The block G has 27 columns. Each of six ordered pairs contributes divergence, change in up-minus-down probability and change in flat probability relative to the target's conditional prior. For each target include $\|\sqrt{p_a}-\sqrt{p_b}\|_2/\sqrt2$, the Hellinger distance between its two source-conditioned laws. For each unordered pair use two one-dimensional Wasserstein distances, separately for bids and asks. The support points are $10^4|P/\mathrm{mid}-1|$ over ten levels weighted by displayed quantity divided by total size on that side. The distance is the integral of the absolute difference of cumulative masses. These six queue-shape distances can retain details absent from the ordinary moments. A gain from the entire block cannot be attributed to conditional divergence alone.

Within a context let $L_{uvy}=\log p_{ab}(y\mid z,u,v)$. Write $M_k$ for uniform averaging along one axis followed by broadcasting. Define

$$
\Gamma_z=(I-M_u)(I-M_v)(I-M_y)L.
$$

Each $M_k$ is symmetric and idempotent under the uniform array inner product. Summing over different axes commutes. The product of their complements is therefore an orthogonal projection. Its image consists of arrays whose sums along all three axes vanish. Indeed any projected array is killed by each $M_k$ and any array killed by all three is fixed. A function missing any one index is annihilated. This also removes the log normalizer independent of $y$, so centering log smoothed counts gives the same result. With three levels on each axis there are $2^3=8$ degrees of freedom per context. The orthogonality holds on the full uniform grid. Empirical state frequencies generally differ.

Contract $\Gamma_z$ at the observed pair $(S_a,S_b)$ with $(-1,0,1)$ and $(0,1,0)$ in the outcome dimension. These contrasts span the two free coordinates of the centered slice. Across three targets this gives six columns of T. The projection describes a third-order log-linear interaction. It is not a spectral point of Strassen's asymptotic tensor spectrum.

**Where a gain can come from.** Conditional on frozen parameters, every law-based feature for target $j$ is a deterministic function $g(Z_j,S_a,S_b)$. It admits the exact representation

$$
g(Z_j,S_a,S_b) = \sum_{z,u,v}g(z,u,v)\,\mathbf1\{(Z_j,S_a,S_b)=(z,u,v)\}.
$$

Exactly one indicator is active. A saturated cell regression can therefore represent every linear combination of these frozen features. This is an expressivity bound, regardless of sample size. It does not imply equal estimated functions. Training features change through time as outcomes mature. Regularization, pooling, sample noise and the target used to learn the encoding matter. The tensor test thus asks whether this particular compression is useful out of sample. Even an exact success cannot establish additional raw Shannon information conditional on the entire input and the fitted state. See the [Lean scope](../lean/V2.md).

Ridge and trees use the [same training sample](v2-predict.md). The augmented regression estimates a correction to ordinary estimates from residualized features. For a fixed ordinary prediction $q$ and correction $r$, the measured gain per observation is exactly $2r(Y-q)-r^2$. In expectation, a useful adjustment must align with the baseline error strongly enough to pay the second term. Nonzero divergence, nonzero tensor norm and an in-sample loss reduction do not establish this alignment. Even if a source has no predictive signal, smoothing can affect marginal and conditional laws differently when cell frequencies differ. Evaluate against the planted and null controls.

## Other estimators and costs

No change is the driftless random-walk forecast. The raw spread rule targets the mean of the highest and lowest log midquote for consensus and of the other two quotes for Coinbase. The volume rule uses five-level displayed depth as weights on log midquotes. The Kalman rule updates log value using the current median, unit process variance per second and unit observation variance in squared bp, initializing at the first available median with variance one after each gap. Each rule subtracts the current reference to predict its change. They share the regression models' prediction mask.

No directed edge is assumed symmetric or required to satisfy a triangle inequality. The original price of an information route, including $\mathcal H(G)=\sum d_{ij}I_{ij}$, would require measured acquisition costs per unit and quantities. None is estimated from predictive KL. [Execution](v2-execution.md) uses fees on dollar notionals, depth, delay, adverse allowance, availability and inventory in distinct ledgers. Receipt of a message at the observer establishes neither receipt by a trader nor a common news event. [Versioned event matching](v2-news.md) has its own evidence requirements. No news is imputed to this experiment.

## Interpreting the projection and the sign scores

The projection annihilates a term of the *input array* whenever that term lacks an axis (and more generally it annihilates the span of such terms). Smoothing counts can create three-axis terms even if the underlying economic probabilities have none. For a state with balanced up and down observations, sample size $n$, and no flat observation, the outcome-centered log flat entry is $-(2/3)\log(n+1)$. Double-centering this over the sources need not be zero. Rare cells can therefore affect even common cells. The [negative controls](v2-synthetic.md) exhibit the effect.

At a five-second null with equally likely directions, a binary source and empty flat class, suppose a context has 400 observations, balanced in every populated cell. The prior fitted probability per direction is $204.5/413.5$, versus $101.5/204.5$ for one source and $50.5/101.5$ for two. Either conditioning can improve fitted log scores without any new information. Sampling error adds a separate effect. At one second the true law can instead be concentrated on a flat move. Both cases illustrate the dependence of the fitted gain on occupancy. These are diagnostics and do not authorize a positive information claim from a nonzero sign score. The Hellinger comparison itself is a nonlinear function of both source states. Even under marginal independence, finite estimates can create apparent joint signal there.

The [methods amendment](../experiments/v2-amendment.md) records the residual-scale correction and the precise market warmup, gap, inference and calibration rules.
