"""Архитектуры текущего сравнения. Обучение находится в comparison.py."""

import torch
from torch import nn

HIDDEN_SIZE = 16
SEED = 42


class LSTMReturnModel(nn.Module):
    def __init__(self, feature_count):
        super().__init__()
        self.lstm = nn.LSTM(feature_count, HIDDEN_SIZE, batch_first=True)
        self.head = nn.Sequential(
            nn.Dropout(0.10),
            nn.Linear(HIDDEN_SIZE, 8),
            nn.Tanh(),
            nn.Linear(8, 1),
        )

    def forward(self, x):
        sequence, _ = self.lstm(x)
        return self.head(sequence[:, -1, :]).squeeze(-1)


class GatedResidualNetwork(nn.Module):
    def __init__(self, input_size, hidden_size, dropout=0.10):
        super().__init__()
        self.project = nn.Linear(input_size, hidden_size)
        self.hidden = nn.Linear(hidden_size, hidden_size)
        self.gate = nn.Linear(hidden_size, hidden_size)
        self.dropout = nn.Dropout(dropout)
        self.norm = nn.LayerNorm(hidden_size)

    def forward(self, x):
        residual = self.project(x)
        z = torch.nn.functional.elu(residual)
        z = self.dropout(self.hidden(z))
        return self.norm(residual + torch.sigmoid(self.gate(z)) * z)


class TFTLiteReturnModel(nn.Module):
    """Компактная модель по мотивам TFT для общей выборки с несколькими признаками."""

    def __init__(self, feature_count):
        super().__init__()
        self.feature_weights = nn.Sequential(
            nn.Linear(feature_count, HIDDEN_SIZE),
            nn.ELU(),
            nn.Linear(HIDDEN_SIZE, feature_count),
        )
        self.feature_embeddings = nn.ModuleList(
            [nn.Linear(1, HIDDEN_SIZE) for _ in range(feature_count)]
        )
        self.local_lstm = nn.LSTM(HIDDEN_SIZE, HIDDEN_SIZE, batch_first=True)
        self.attention = nn.MultiheadAttention(
            embed_dim=HIDDEN_SIZE, num_heads=4, dropout=0.10, batch_first=True
        )
        self.attn_norm = nn.LayerNorm(HIDDEN_SIZE)
        self.gated_residual = GatedResidualNetwork(HIDDEN_SIZE, HIDDEN_SIZE)
        self.head = nn.Sequential(
            nn.Dropout(0.10),
            nn.Linear(HIDDEN_SIZE, 8),
            nn.ELU(),
            nn.Linear(8, 1),
        )

    def forward(self, x):
        weights = torch.softmax(self.feature_weights(x), dim=-1)
        # Суммируем постепенно, не создавая тензор [пакет, время, признаки, скрытые состояния].
        selected = self.feature_embeddings[0](x[..., :1]) * weights[..., :1]
        for i in range(1, len(self.feature_embeddings)):
            embedded = self.feature_embeddings[i](x[..., i : i + 1])
            selected = selected + embedded * weights[..., i : i + 1]
        local, _ = self.local_lstm(selected)
        attended, _ = self.attention(local, local, local, need_weights=False)
        fused = self.attn_norm(local + attended)
        fused = self.gated_residual(fused)
        return self.head(fused[:, -1, :]).squeeze(-1)


def make_volatility_model():
    """Создаёт выбранный LightGBM. Отсутствие зависимости не подменяет метод исследования."""
    from lightgbm import LGBMRegressor

    return LGBMRegressor(
        objective="regression",
        n_estimators=180,
        learning_rate=0.03,
        num_leaves=15,
        max_depth=-1,
        min_child_samples=35,
        subsample=0.85,
        subsample_freq=1,
        colsample_bytree=0.90,
        reg_lambda=5.0,
        random_state=SEED,
        n_jobs=1,
        verbosity=-1,
    ), "LightGBM"
