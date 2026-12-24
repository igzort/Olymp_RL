import os
import torch
import csv
import numpy as np
from arena_env import OlympArenaEnv
from stable_baselines3.common.vec_env import SubprocVecEnv
from sb3_contrib.common.wrappers import ActionMasker
from sb3_contrib import MaskablePPO
from stable_baselines3.common.callbacks import BaseCallback

N_ENVS, TOTAL_STEPS = 6, 25_000_000
LOG_CSV = "training_log.csv"
LOG_FIELDS = ["fight_num", "total_steps", "matchup", "winner", "duration_sec",
              "dmg_a", "dmg_e", "mp_a", "mp_e", "heal_a", "heal_e", "skills_a", "skills_e"]


def make_env(rank, seed):
    def thunk():
        try:
            env = OlympArenaEnv(seed=seed + rank, use_self_play=True)
        except TypeError:
            env = OlympArenaEnv(seed=seed + rank)
            env.use_self_play = True
        return ActionMasker(env, lambda e: e.action_masks())
    return thunk


class SelfPlayCB(BaseCallback):
    def __init__(self, vec):
        super().__init__()
        self.vec = vec
        self.wins = []
        self.fight_num = 0
        self.last_opp = 0
        self.last_save = 0
        # создать CSV с заголовком, если ещё нет
        if not os.path.exists(LOG_CSV):
            with open(LOG_CSV, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(LOG_FIELDS)

    def _on_step(self):
        for info in self.locals.get("infos", []):
            summary = info.get("fight_summary")
            if summary:
                self.fight_num += 1
                if self.fight_num == 1 or self.fight_num % 100 == 0:
                    row = [
                        self.fight_num, self.num_timesteps,
                        summary.get("matchup"), summary.get("winner"),
                        round(summary.get("duration_sec", 0.0), 3),
                        round(summary.get("dmg_a", 0.0), 3),
                        round(summary.get("dmg_e", 0.0), 3),
                        round(summary.get("mp_a", 0.0), 3),
                        round(summary.get("mp_e", 0.0), 3),
                        round(summary.get("heal_a", 0.0), 3),
                        round(summary.get("heal_e", 0.0), 3),
                        summary.get("skills_a", 0),
                        summary.get("skills_e", 0),
                    ]
                    with open(LOG_CSV, "a", newline="", encoding="utf-8") as f:
                        csv.writer(f).writerow(row)
            if info.get("winner"):
                self.wins.append(1 if info["winner"] == "agent" else 0)
        if len(self.wins) >= 64:
            print(f"t={self.num_timesteps} winrate={np.mean(self.wins):.2f}")
            self.wins = []
        # оппонент строго раз в 25_000 шагов
        if self.num_timesteps - self.last_opp >= 25_000:
            torch.save(self.model.policy.state_dict(), "opp_weights.pt")
            self.vec.env_method("load_opp_weights", "opp_weights.pt")
            self.last_opp = self.num_timesteps
            print(f"t={self.num_timesteps} веса оппонента сохранены и загружены в воркеры")
        # сохранение строго раз в 50_000 шагов
        if self.num_timesteps - self.last_save >= 50_000:
            self.model.save("olymp_bot.zip")
            self.last_save = self.num_timesteps
            print(f"t={self.num_timesteps} автосохранение olymp_bot.zip")
        return True


if __name__ == "__main__":
    vec = SubprocVecEnv([make_env(i, i * 1000) for i in range(N_ENVS)])
    model_path = "olymp_bot.zip"
    model_kwargs = dict(
        policy="MlpPolicy", env=vec, device="cpu", verbose=1, seed=7,
        learning_rate=3e-4, n_steps=8192, batch_size=512, n_epochs=4,
        gamma=0.99, gae_lambda=0.95, clip_range=0.2, ent_coef=0.03, policy_kwargs=dict(net_arch=[256, 256]),
    )
    if os.path.exists(model_path):
        try:
            model = MaskablePPO.load(model_path, env=vec)
        except ValueError:
            os.replace(model_path, "olymp_bot_backup_800.zip")
            print(
                "observation_space не совпадает со старой моделью: olymp_bot.zip renamed -> olymp_bot_backup_800.zip, "
                "инициализируем новую MaskablePPO с нуля"
            )
            model = MaskablePPO(**model_kwargs)
    else:
        model = MaskablePPO(**model_kwargs)
    model.learn(total_timesteps=TOTAL_STEPS, callback=SelfPlayCB(vec), progress_bar=True)
    model.save("olymp_bot.zip")
    print("Готово! Модель olymp_bot.zip сохранена.")
    vec.close()
