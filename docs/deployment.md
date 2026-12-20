# Архитектура и развёртывание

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

Цель `train` в Dockerfile содержит DVC с поддержкой S3. Образ API содержит только зависимости инференса и ONNX. Для воспроизведения из открытого источника в Bash:

```bash
docker build --target train -t scoring-train .
mkdir -p release
docker run --rm -v "$PWD/release:/app/release" scoring-train sh -ec 'python -m src.data.uci && python -m src.models.release data/raw/uci.csv'
```

Если команда уже хранит данные в DVC, смонтируйте собственный `.dvc/config.local` с описанием remote и передайте временные учётные данные во время запуска. Вместо загрузчика используйте `dvc pull data/raw/uci.csv.dvc -r artifacts`. Предварительно хранилище artifacts должно содержать соответствующий объект. В новом бакете объектов нет. Исходный локальный remote предыдущего проекта для запуска не нужен.

Для GPU в отдельном окружении с совместимыми CUDA и cuDNN установите зависимости проекта, затем замените пакет CPU:

```bash
python -m pip uninstall -y onnxruntime
python -m pip install onnxruntime-gpu==1.23.2
python -m src.models.release data/raw/uci.csv --gpu --out release/gpu
```

При отсутствии CUDAExecutionProvider программа завершается с ошибкой. Для сравнения запустите тот же сценарий без `--gpu` на CPU-инстансе и сохраните оба JSON с указанием типа ВМ. GPU проверяется для FP32. INT8 измеряется на CPU.

## Yandex Cloud

Для повторения облачного прогона используйте [инструкцию для одного CPU-узла](cloud/README.md). Ниже приведён основной вариант из `infra/` с отдельной сетью и удалённым состоянием. Схема в начале документа показывает целевую архитектуру. В демо вместо Ingress использовался port-forward, а образы публиковались в Yandex Container Registry.

Terraform описывает одно зональное окружение. Модули описывают VPC, группа безопасности, Managed Kubernetes с Calico, группы узлов, закрытый бакет артефактов с версиями и Cloud Logging для управляющей плоскости. Потеря всей зоны остаётся риском. Создание ресурсов платное.

1. Подготовьте отдельный закрытый бакет состояния с версионированием. Для S3 backend передайте AWS_ACCESS_KEY_ID и AWS_SECRET_ACCESS_KEY через окружение, для провайдера используйте YC_TOKEN, YC_CLOUD_ID и при необходимости YC_STORAGE_ACCESS_KEY и YC_STORAGE_SECRET_KEY. Не сохраняйте ключи в проекте.
2. Задайте переменные TF_VAR_folder, TF_VAR_bucket (глобально уникальное имя бакета артефактов), TF_VAR_admin_cidr (доверенный адрес /32 для API кластера и runner). Зона по умолчанию ru-central1-a. Для GPU отдельно проверьте квоты, доступность платформы, драйвер и device plugin, затем задайте TF_VAR_gpu=true. Без этого создаётся только CPU-группа.
3. Выполните и изучите план. Удалённое состояние общее, параллельные изменения запрещайте на уровне процесса выпуска.

```bash
terraform -chdir=infra init -backend-config="bucket=$STATE_BUCKET"
terraform -chdir=infra validate
terraform -chdir=infra plan -out=credit.tfplan
```

После проверки состава, доступа и стоимости команда `terraform -chdir=infra apply credit.tfplan` создаёт инфраструктуру. Подключитесь через `yc managed-kubernetes cluster get-credentials credit --external`. Настройте контроллер Ingress класса nginx, разрешите трафик балансировщика к выбранным NodePort только из нужных сетей, установите metrics-server и подготовьте DNS. Настройка балансировщика зависит от сети и не входит в модуль. Для учебного стенда достаточно внутреннего доступа.

## Выпуск

При push и pull request workflow обучает сеть, проверяет конвертацию, запускает тесты, Terraform, Kustomize, собирает образы, проверяет HTTP и запускает Trivy. Для публикации нужны main, событие вне pull request и переменная ENABLE_DEPLOY=true. Устанавливайте её только после подготовки инфраструктуры.

- Нужен изолированный Linux runner с меткой scoring-deploy, bash, kubectl и доступом к API кластера. Ограничьте его доверенными workflow. Для staging и production подготовьте одноимённые namespaces и GitHub Environments. У каждого свои SCORING_HOST и секрет KUBECONFIG_B64 с минимальными правами на namespace, включая services/proxy. Для production настройте обязательное одобрение.
- В каждом namespace нужны TLS Secret scoring-tls и Secret scoring-auth с ключом auth в формате htpasswd. Для закрытых пакетов GHCR привяжите imagePullSecret к default ServiceAccount. Секреты в манифесты не включены.
- Образы получают тег SHA и идентификатор запуска. После rolling update проверяются обе реплики и три запроса готовности через API кластера. Staging получает 20% INT8, production использует FP32. Ошибка staging блокирует production.
- Проверить без кластера можно командой `kubectl kustomize deploy/k8s`. Домены и имена образов в исходной сборке демонстрационные, подстановка выполняется в `deploy/rollout.sh`.

## Переобучение

Для Docker Compose есть [инструкция по локальному запуску](airflow.md). Для отдельного планировщика разместите `dags/scoring.py` в Airflow 2.10 с Python 3.12. В окружении воркера нужны `src` в PYTHONPATH и зависимости обучения в интерпретаторе SCORING_PYTHON (по умолчанию Python воркера). На общем томе SCORING_HOME подготовьте:

- `release/` с эталоном reference.csv и моделью fp32.onnx одного выпуска.
- `train.csv` с полной размеченной выборкой для следующего обучения.
- `current.csv` со свежими 23 признаками. После созревания меток добавьте default.payment.next.month. Источник выгрузки внешний, API не хранит персональные данные.

DAG ежедневно проверяет окно и обучает по понедельникам, при изменении train.csv или сигнале дрейфа. Первый запуск обучает всегда. Порог ROC-AUC кандидата 0,70 выбран для учебного примера. Кандидаты сохраняются в candidates по времени запуска. Вывод в production требует отдельной проверки на отложенном временном периоде. В текущей версии CI обучается на UCI и не подхватывает кандидата автоматически.
