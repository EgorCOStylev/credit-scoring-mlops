# Мониторинг и реагирование

Локально в Docker Compose проверили сбор метрик Prometheus, передачу журналов в Loki и срабатывание правила Grafana на тестовой ошибке. [Результаты и снимки экранов](../README.md#локальный-мониторинг) относятся к этому стенду. В облачном кластере сбор телеметрии и откат версии не проверяли. Внешние получатели уведомлений не настроены.

## Установка мониторинга в Kubernetes

Для установки требуются Helm, kubectl, StorageClass по умолчанию и доступ к namespace monitoring. Команды Bash создают ресурсы в выбранном кластере. Сначала проверьте контекст и доступные квоты. Для повторяемых установок закрепите версии чартов после прогона на своём стенде.

```
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update
cd deploy/monitoring
helm upgrade --install metrics prometheus-community/kube-prometheus-stack -n monitoring --create-namespace -f prometheus.yaml
helm upgrade --install loki grafana/loki -n monitoring -f loki.yaml
helm upgrade --install alloy grafana/alloy -n monitoring -f alloy.yaml
kubectl -n monitoring apply -f rules.yaml
kubectl -n monitoring create configmap scoring-dashboard --from-file=scoring.json --dry-run=client -o yaml | kubectl apply -f -
kubectl -n monitoring label configmap scoring-dashboard grafana_dashboard=1 --overwrite
kubectl -n monitoring create configmap scoring-alerts --from-file=logs.yaml --dry-run=client -o yaml | kubectl apply -f -
kubectl -n monitoring label configmap scoring-alerts grafana_alert=1 --overwrite
kubectl -n monitoring port-forward svc/metrics-grafana 3000:80
```

Откройте Grafana на localhost:3000. Проверьте UID источников prometheus и loki, доступность ServiceMonitor и поступление логов. После тестового запроса на панели должны появиться вариант модели, частота запросов и p95. Prometheus использует метрики kube-state-metrics и kubelet для реплик, CPU и памяти. Alloy читает stdout и stderr через Kubernetes API. Loki работает в одной реплике с локальным томом, только для закрытой учебной сети. Уведомления требуют настройки получателей в Alertmanager и Grafana. В проекте нет адресов получателей или сторонних токенов.

## Недоступность или ошибки

1. При ScoringUnavailable проверьте реплики, события и последний rollout. Подставьте нужное окружение в NS.
2. При ScoringErrors или Inference errors сопоставьте время роста ошибок с изменением тега образа. В Loki используйте запрос `{namespace="staging",container="backend"} |= "inference_failed"`. Не добавляйте в логи клиентские поля.
3. Если проблема появилась с новым выпуском, остановите дальнейшее продвижение. Проверьте историю и наличие предыдущей рабочей ревизии. Для восстановления используйте rollback затронутого Deployment. При первой установке нужен повторный выпуск исправленного образа.

```bash
NS=staging
kubectl -n "$NS" get pods,svc,hpa
kubectl -n "$NS" describe deployment backend
kubectl -n "$NS" logs -l app=backend --tail=50
kubectl -n "$NS" rollout history deployment/backend
# Только если предыдущая ревизия проверена
kubectl -n "$NS" rollout undo deployment/backend
kubectl -n "$NS" rollout status deployment/backend
```

Повторите запрос с tests/data/example_request.json. Проверьте номер ревизии и отсутствие новых ошибок в течение пяти минут. При росте задержки без ошибок проверьте CPU throttling, HPA и свободные ресурсы узлов. Не повышайте лимиты до проверки причины.

## Сдвиг данных и деградация качества

Проверьте период, схему и полноту данных в `current.csv`. Откройте `drift.html` и `status.json` для той же даты запуска и версии модели. Для запуска переобучения достаточно одного из трёх условий.

- Распределение изменилось как минимум у 30% признаков.
- ROC-AUC снизился более чем на 0,05 относительно эталона.
- Средневзвешенная абсолютная разница в доле дефолтов между сопоставимыми группами риска превысила 5 процентных пунктов.

Группы задаются интервалами вероятности шириной 0,1. В каждой выборке требуется минимум 30 записей на группу. Веса пропорциональны размеру текущей группы. Это косвенный признак изменения связи признаков и исхода. Без полных меток обоих классов качество и условный сдвиг остаются null. Если причина в ошибке выгрузки, сначала исправьте источник. Проверьте кандидата на более позднем периоде до смены версии.
