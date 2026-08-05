# Run `clf-2026-07-03-a` — binary click classifier

## Model

```python
class ClickNet(nn.Module):
    def __init__(self, n_features):
        super().__init__()
        self.body = nn.Sequential(
            nn.Linear(n_features, 256), nn.ReLU(),
            nn.Linear(256, 64), nn.ReLU(),
            nn.Linear(64, 1),
            nn.Sigmoid(),
        )

    def forward(self, x):
        return self.body(x)


model = ClickNet(n_features=48)
criterion = nn.BCEWithLogitsLoss()
optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=0.01)
```

Data: 1.4M rows, 12.1% positive, shuffled, standardised with statistics fitted on
the training split only. Batch size 512.

## Log

```
epoch  1 | train_loss 0.6931 | val_loss 0.6931 | val_auc 0.501 | grad_norm 1.4e-03
epoch  2 | train_loss 0.6930 | val_loss 0.6931 | val_auc 0.504 | grad_norm 9.7e-04
epoch  3 | train_loss 0.6929 | val_loss 0.6930 | val_auc 0.502 | grad_norm 8.1e-04
epoch  4 | train_loss 0.6929 | val_loss 0.6930 | val_auc 0.508 | grad_norm 7.6e-04
epoch  8 | train_loss 0.6928 | val_loss 0.6930 | val_auc 0.511 | grad_norm 6.9e-04
epoch 12 | train_loss 0.6927 | val_loss 0.6929 | val_auc 0.509 | grad_norm 6.4e-04
epoch 20 | train_loss 0.6927 | val_loss 0.6929 | val_auc 0.512 | grad_norm 6.1e-04
```

Predictions after 20 epochs: min 0.4993, max 0.5008, mean 0.5001.

Raising the learning rate to 3e-3 and to 1e-2 changed nothing. Training on 10x
more data changed nothing. A gradient-boosted baseline on the same features gets
val AUC 0.78.
