# 高等数学与工程力学综合公式演示（v1.1）

### 1. 分段函数与大括号方程组

$$
f(x) = \begin{cases}
\frac{\sin x}{x}, & x > 0 \\
1, & x = 0 \\
x^2 + 2x, & x < 0
\end{cases}
$$

### 2. 状态空间矩阵与行列式

二自由度悬架系统状态方程矩阵形式：

$$
\begin{bmatrix} \dot{x}_1 \\ \dot{x}_2 \end{bmatrix} = \begin{bmatrix} 0 & 1 \\ -\frac{k}{m} & -\frac{c}{m} \end{bmatrix} \begin{bmatrix} x_1 \\ x_2 \end{bmatrix} + \begin{pmatrix} 0 \\ \frac{1}{m} \end{pmatrix} u(t), \quad \det(A) = \begin{vmatrix} 0 & 1 \\ -\frac{k}{m} & -\frac{c}{m} \end{vmatrix} = \frac{k}{m}
$$

### 3. 定积分、级数求和、极限与自适应大括号

$$
I = \int_{0}^{\infty} e^{-s t} \cos(\omega t)\,dt = \frac{s}{s^2 + \omega^2}, \qquad S_n = \sum_{i=1}^{n} \left( \frac{1}{i} - \frac{1}{i+1} \right) = 1 - \frac{1}{n+1}
$$

$$
\lim_{x \to 0} \left[ \frac{\sqrt{1+x} - 1}{x} \right] = \frac{1}{2}, \qquad \vec{F} = m\vec{a}, \quad \hat{e}_r \perp \hat{e}_\theta
$$
