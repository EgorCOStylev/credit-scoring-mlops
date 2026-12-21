# Проверка проекта

Локальная проверка на Windows с Python 3.13.9. Прогон выполнен 20 декабря 2026 г.

| Часть | Результат |
|---|---|
| Исходные данные | UCI, 30 000 строк, 6 636 дефолтов. Повторная подготовка из ZIP совпала с указателем DVC. |
| Модели | Обучение, проверка графа, сопоставление вероятностей FP32, оценка INT8 и [замеры CPU](benchmark.json) выполнены. |
| API | TestClient, полная модель FP32, пример из tests/data/example_request.json. Вероятность 0,122336, класс 0. |
| Тесты | 39 passed, 6 warnings. В том числе исходные тесты, две версии API, невалидные данные, манифесты и искусственный сдвиг. |
| Evidently | На эталоне доля дрейфующих признаков, падение ROC-AUC и изменение частот равны 0. Переобучение не запрошено. |
| Terraform | 1.11.4, провайдер Yandex 0.268.0. fmt и validate успешны, init выполнен с отключённым backend. |
| Контейнеры и Kubernetes | Compose запущен, прогноз через frontend получен. Из 30 запросов к backend 25 обработаны FP32 и 5 INT8. В Kubernetes v1.32.2 на Docker Desktop проверены 4 пода, распределение между репликами и 86 успешных запросов во время rolling restart. |
| GitHub Actions | [Запуск №4](https://github.com/EgorCOStylev/credit-scoring-mlops/actions/runs/50585485087) на коммите `ad9896c`. Задания build и test прошли, включая сканирование обоих образов. Публикация и развёртывание пропущены. |
| Airflow | Airflow 2.10.5, три успешных запуска через airflow dags test. Созданы два кандидата и подтверждён пропуск обучения. [Протокол](airflow.md#результаты-проверки). |

## Точность INT8 при пакетной обработке

В [основном отчёте](benchmark.json) точность INT8 измерена при обработке по одной записи. Для проверки влияния размера пакета использовали те же 6 000 клиентов в исходном порядке. Для каждого клиента сравнили прогноз INT8 с вероятностью scikit-learn из столбца `reference_pd`.

| Записей за вызов | Максимальная абсолютная разница вероятностей |
|---:|---:|
| 1 | 0,0124 |
| 64 | 0,1263 |
| 6 000 | 0,2013 |

После локального обучения выполните этот код в Python из корня проекта.

```python
import numpy as np
import pandas as pd
from src.features.build_features import RAW_COLUMNS
from src.models.release import runtime

data = pd.read_csv("release/reference.csv")
x = data[RAW_COLUMNS].to_numpy(dtype=np.float32)
ref = data["reference_pd"].to_numpy()
predict = runtime("release/int8.onnx")
for size in (1, 64, len(x)):
    values = np.concatenate([predict(x[i:i + size]) for i in range(0, len(x), size)])
    print(size, round(float(np.max(np.abs(values - ref))), 4))
```

## Проверка образов в CI

В [запуске №3](https://github.com/EgorCOStylev/credit-scoring-mlops/actions/runs/50584468050) Trivy заблокировал образ фронтенда из-за CVE-2026-111497. После обновления `brotli-libs` с `1.2.0-r1` до `1.2.1-r0` та же проверка прошла без изменения порога блокировки. [История запусков](img/actions_scoring.png).

## Облачный прогон

[Протокол Yandex Cloud](cloud/README.md) содержит снимки кластера, группы узлов, реестра, Deployments и результата INT8. В текстовых файлах сохранены ответ FP32 и статусы подов. После проверки ресурсы демо удалены. Для перенесённой в репозиторий конфигурации выполнен новый план Terraform без повторного развёртывания.

## Локальный мониторинг

Prometheus собирал метрики API, а Grafana отображала число прогнозов и задержку. Для проверки обработки ошибок в Loki отправили тестовую запись с меткой `service=demo`. [Правило Grafana](img/alert_firing.png) перешло в состояние `Firing`. Порядок диагностики описан в [инструкции по реагированию на сбои](runbook.md).
