# Date digit CNN — digits_20261125_231155

Trained on MNIST + digits rendered with the TRAIN handwriting fonts ['Caveat', 'Dancing Script', 'Homemade Apple', 'Indie Flower', 'Kalam', 'Nothing You Could Do', 'Shadows Into Light'] + train-split date-box cells. Never trained on the held-out test fonts ['Cedarville Cursive', 'La Belle Aurore', 'Reenie Beanie'].

- validation cells (train fonts): digit accuracy **0.9984**
- test cells (held-out fonts, n=3656 digits / 457 cheques): digit accuracy **0.9882**, full 8-digit date (argmax, no calendar constraint) **0.9387**
- MNIST test: 0.9890
- training time 2.3 min
