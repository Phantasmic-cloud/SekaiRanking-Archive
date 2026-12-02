# SekaiRanking-Archive

Project Sekai 各服榜线历史存档与实时预测数据。

## 目录结构

```
archive/{region}/{event_id}/
├── history.csv.gz    # 全量榜线采样（gzip，列见下）
├── final.json        # 定榜最终分数
├── eval.json         # 该期预测 vs 定榜的误差
└── meta.json         # 元信息（活动时间、档位、行数、sha256）
forecast/track/{region}/{event_id}.jsonl.gz   # 该期预测轨迹（每次预测一行，活动结束后归档）
meta/events.json      # 全部活动索引
```

`latest` 分支存放正在进行的活动的实时数据：

```
latest/{region}.json              # 最新完整预测快照
latest/track/{region}.jsonl.gz    # 实时预测轨迹（每次预测追加一行）
```

## 数据格式

### history.csv.gz

| 列 | 说明 |
| --- | --- |
| `event_id` | 活动 ID |
| `to_end_hour` | 距活动结束的小时数 |
| `from_start_hour` | 距活动开始的小时数 |
| `score` | 该排名在采样时刻的活动点数 |
| `rank` | 排名（档位） |
| `timestamp` | 采样时间，Unix 秒（UTC） |

### final.json

```json
{
  "region": "jp",
  "event_id": 227,
  "name": "活动名称",
  "start_at": 1777000000000,
  "aggregate_at": 1777800000000,
  "final_scores": { "10": 375566144, "100": 139221978 },
  "sampled_at": 1777790000,
  "source": "local_db | archived_db | history_csv_last_sample"
}
```

### eval.json

`available` 为 `true` 时，`errors` 里是每档的「最后一次预测值 / 定榜值 / 绝对误差 / 相对误差」。

### forecast/track/*.jsonl.gz

每行一次预测：

```json
{"ts":1796191264,"event_id":228,"scores":{"10":376865308,"100":140071591}}
```

`ts` 为预测时间（Unix 秒），`scores` 为每档的预测最终分数。实时轨迹在 `latest` 分支，活动结束后归档到 `archive` 对应目录。

## 实时预测

```bash
curl https://raw.githubusercontent.com/Phantasmic-cloud/SekaiRanking-Archive/latest/latest/jp.json
```

## 免责声明

- 游戏数据版权归 **SEGA / Colorful Palette** 所有，本仓库仅做数据聚合与研究用途，请勿用于商业用途。
