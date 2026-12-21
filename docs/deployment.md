# Архитектура и развёртывание

Схема показывает целевую архитектуру. На [стенде в Yandex Cloud](cloud/README.md) образы хранились в Yandex Container Registry, а доступ к приложению обеспечивал `kubectl port-forward`. Сбор метрик и журналов проверяли локально в Docker Compose.

```mermaid
flowchart LR
  U[UCI / DVC] --> T[MLP и StandardScaler]
  T --> O[ONNX FP32 и INT8]
  O --> C[GitHub Actions]
  C --> R[GHCR]
  R --> K[Kubernetes]
  I[Ingress с TLS] --> F[Frontend]
  I --> B[FastAPI]
  F --> B
  K --> B
  B --> P[Prometheus]
  B --> L[Alloy и Loki]
  L --> G[Grafana]
  P --> G
  W[Выгрузка признаков и исходов] --> E[Evidently]
  E --> A[Airflow]
  A --> D[Кандидат на проверку]
```

## Повторяемое обучение

В `Dockerfile` для обучения предусмотрен отдельный этап `train` с DVC и поддержкой S3. В образ API входят только код сервиса, зависимости для расчёта прогнозов и модели ONNX. В GitHub Actions модель обучается на данных UCI в окружении Python 3.12. Сборку образа `train` и загрузку данных из S3 через DVC в этом запуске не проверяли.

Чтобы запустить обучение в контейнере на открытых данных UCI, выполните команды в Bash.

```bash
docker build --target train -t scoring-train .
mkdir -p release
docker run --rm -v "$PWD/release:/app/release" scoring-train sh -ec 'python -m src.data.uci && python -m src.models.release data/raw/uci.csv'
```

Для загрузки через DVC укажите хранилище `artifacts` в `.dvc/config.local` и подключите файл к контейнеру по пути `/app/.dvc/config.local`. Передайте временные учётные данные при запуске. Замените `python -m src.data.uci` в команде выше на `dvc pull data/raw/uci.csv.dvc -r artifacts`. В хранилище должна быть версия данных, указанная в `uci.csv.dvc`.

## Сравнение производительности

В [отчёте](benchmark.json) приведены локальные замеры на CPU. Для измерения производительности FP32 на GPU подготовьте отдельное окружение с совместимыми CUDA и cuDNN. Установите зависимости проекта и замените пакет ONNX Runtime.

```bash
python -m pip uninstall -y onnxruntime
python -m pip install onnxruntime-gpu==1.23.2
python -m src.models.release data/raw/uci.csv --gpu --out release/gpu
```

При отсутствии CUDAExecutionProvider программа завершается с ошибкой. Для сравнения запустите тот же сценарий без `--gpu` на CPU-инстансе и сохраните оба JSON с указанием типа ВМ. GPU проверяется для FP32. INT8 измеряется на CPU.

## Yandex Cloud

В каталоге `infra/` описана конфигурация с отдельной сетью и удалённым состоянием Terraform в Object Storage. Для неё выполнена проверка `terraform validate` с отключённым backend. В облаке развернули [одноузловой вариант](cloud/README.md) с локальным состоянием. В нём не проверяли удалённое хранение состояния, GPU, Cloud Logging, масштабирование, Ingress, TLS и аутентификацию.

Модули Terraform задают сеть VPC, группу безопасности, кластер Managed Kubernetes с Calico, группы узлов, закрытый бакет с версионированием артефактов и отправку журналов управляющей плоскости в Cloud Logging. Все узлы размещаются в одной зоне доступности. При отказе зоны сервис будет недоступен. Создание ресурсов тарифицируется.

1. Подготовьте отдельный закрытый бакет состояния с версионированием. Для S3 backend передайте AWS_ACCESS_KEY_ID и AWS_SECRET_ACCESS_KEY через окружение, для провайдера используйте YC_TOKEN, YC_CLOUD_ID и при необходимости YC_STORAGE_ACCESS_KEY и YC_STORAGE_SECRET_KEY. Не сохраняйте ключи в проекте.
2. Задайте переменные TF_VAR_folder, TF_VAR_bucket (глобально уникальное имя бакета артефактов), TF_VAR_admin_cidr (доверенный адрес /32 для API кластера и runner). Зона по умолчанию ru-central1-a. Для GPU отдельно проверьте квоты, доступность платформы, драйвер и device plugin, затем задайте TF_VAR_gpu=true. Без этого создаётся только CPU-группа.
3. Сформируйте план и проверьте список ресурсов. Чтобы избежать одновременной записи в общее состояние, запускайте операции Terraform последовательно.

```bash
terraform -chdir=infra init -backend-config="bucket=$STATE_BUCKET"
terraform -chdir=infra validate
terraform -chdir=infra plan -out=credit.tfplan
```

После проверки состава, доступа и стоимости команда `terraform -chdir=infra apply credit.tfplan` создаёт инфраструктуру. Подключитесь через `yc managed-kubernetes cluster get-credentials credit --external`. Настройте контроллер Ingress класса nginx, разрешите трафик балансировщика к выбранным NodePort только из нужных сетей, установите metrics-server и подготовьте DNS. Настройка балансировщика зависит от сети и не входит в модуль. Для учебного стенда достаточно внутреннего доступа.

## Выпуск

При отправке изменений, создании pull request или ручном запуске [GitHub Actions](../.github/workflows/ci-cd.yml) обучает модель и проверяет экспорт в ONNX. В задании `test` выполняются тесты, проверка Terraform, сборка манифестов Kustomize и Docker-образов, запрос к API и сканирование Trivy.

В [запуске №4](verification.md) прошли `build` и `test`. Публикацию в GHCR и автоматическое развёртывание в обоих окружениях в этом запуске пропустили. Чтобы включить их для ветки `main`, подготовьте окружения и задайте переменную репозитория `ENABLE_DEPLOY=true`. При проверке pull request выпуск отключён.

- Нужен изолированный Linux runner с меткой scoring-deploy, bash, kubectl и доступом к API кластера. Ограничьте его доверенными workflow. Для staging и production подготовьте одноимённые namespaces и GitHub Environments. У каждого свои SCORING_HOST и секрет KUBECONFIG_B64 с минимальными правами на namespace, включая services/proxy. Для production настройте обязательное одобрение.
- В каждом namespace нужны TLS Secret scoring-tls и Secret scoring-auth с ключом auth в формате htpasswd. Для закрытых пакетов GHCR привяжите imagePullSecret к default ServiceAccount. Секреты в манифесты не включены.
- Тег образа состоит из SHA коммита и идентификатора запуска. [Скрипт выпуска](../deploy/rollout.sh) ожидает завершения обновления фронтенда и API, затем трижды запрашивает `/health` через API кластера. В `staging` доля INT8 составляет 20%, в `production` используется FP32. Сбой в `staging` блокирует переход в `production`. Откат выполняется вручную по [инструкции](runbook.md).
- Проверить без кластера можно командой `kubectl kustomize deploy/k8s`. Домены и имена образов в исходной сборке демонстрационные, подстановка выполняется в `deploy/rollout.sh`.

## Переобучение

Для Docker Compose есть [инструкция по локальному запуску](airflow.md). Для отдельного планировщика разместите `dags/scoring.py` в Airflow 2.10 с Python 3.12. В окружении воркера нужны `src` в PYTHONPATH и зависимости обучения в интерпретаторе SCORING_PYTHON (по умолчанию Python воркера). На общем томе `SCORING_HOME` разместите следующие файлы и каталог.

- `release/` с эталоном reference.csv и моделью fp32.onnx одного выпуска.
- `train.csv` с полной размеченной выборкой для следующего обучения.
- `current.csv` с 23 признаками клиентов за текущий период. Когда станут известны фактические исходы, добавьте столбец `default.payment.next.month`. Данные поступают из внешней системы.

DAG ежедневно проверяет окно и обучает по понедельникам, при изменении train.csv или сигнале дрейфа. Первый запуск обучает всегда. Порог ROC-AUC кандидата 0,70 выбран для учебного примера. Кандидаты сохраняются в candidates по времени запуска. Вывод в production требует отдельной проверки на отложенном временном периоде. В текущей версии CI обучается на UCI и не подхватывает кандидата автоматически.
