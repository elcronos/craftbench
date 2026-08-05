# Run `seq2seq-2026-07-05-c` — fine-tune, 8xA100, mixed precision

## Setup

```python
model = AutoModelForCausalLM.from_pretrained(BASE).cuda()
model, optimizer = model.half(), torch.optim.AdamW(model.parameters(), lr=1e-5)

scheduler = get_cosine_schedule_with_warmup(
    optimizer, num_warmup_steps=500, num_training_steps=20_000
)

for step, batch in enumerate(loader):
    with torch.autocast("cuda", dtype=torch.float16):
        loss = model(**batch).loss
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()
    optimizer.zero_grad()
```

No `GradScaler` is used. The same script trained fine last month, when it ran in
fp32 on a different cluster.

## Log

```
step   50 | lr 1.0e-06 | loss 2.9143 | grad_norm 1.83   | scale    -
step  200 | lr 4.0e-06 | loss 2.3317 | grad_norm 1.21   | scale    -
step  400 | lr 8.0e-06 | loss 2.0554 | grad_norm 0.97   | scale    -
step  620 | lr 1.0e-05 | loss 1.9902 | grad_norm 0.41   | scale    -
step  780 | lr 1.0e-05 | loss 1.9871 | grad_norm 0.08   | scale    -
step  900 | lr 1.0e-05 | loss 1.9870 | grad_norm 0.00   | scale    -
step 1100 | lr 9.9e-06 | loss 1.9870 | grad_norm 0.00   | scale    -
step 1400 | lr 9.9e-06 | loss 1.9870 | grad_norm 0.00   | scale    -
```

Weight checksums are identical from step ~900 onward: the parameters have stopped
moving. Loss is not NaN. Reducing the learning rate to 1e-6 makes the plateau
arrive sooner. Switching the run back to fp32 trains normally.
