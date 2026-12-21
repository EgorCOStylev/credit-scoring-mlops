# Развёртывание сервиса кредитного скоринга в Yandex Cloud

[Проект](../../README.md) · [Основная архитектура](../deployment.md)

20 декабря 2026 года проверили два варианта модели на одном демонстрационном запросе в Yandex Managed Service for Kubernetes. Оба результата округляются до **12,23%**. Совпадение на одном примере не гарантирует равенства моделей на всей выборке.

| Этап | Результат |
|---|---|
| [Кластер credit](cluster.png) | Running, Healthy. Kubernetes v1.35.1, зона ru-central1-a |
| [Группа cpu](node-group.png) | Один узел, 2 vCPU, 8 ГиБ памяти, HDD 30 ГиБ |
| [Реестр](registry.png) | backend и frontend с тегом demo |
| [Deployments](deployments.png) | У каждого компонента готовы 2 из 2 реплик |
| [Состояние подов](yc-pods.txt) | Через 10 минут после первого замера все четыре пода по-прежнему имели статус `Running`. Счётчики перезапусков оставались на нуле. |
| [Ответ API](yc-verification.txt) | FP32, вероятность 0,1223355, класс 0, ревизия yc-demo |
| [Веб-интерфейс](prediction-int8.png) | INT8, вероятность 12,23%, ревизия yc-demo |

```mermaid
flowchart LR
    B[Браузер] -->|localhost 18081| T[kubectl port-forward]
    T --> F[NGINX]
    F -->|POST /predict| S[Service backend]
    S --> A[FastAPI]
    A --> M[ONNX Runtime · FP32 или INT8]
```

Для стенда использовали существующую подсеть и отдельную группу безопасности. Terraform хранил состояние локально. Внешний доступ к API кластера ограничили IP-адресом администратора (`/32`). Чтобы уложиться в квоты, число ядер узла уменьшили с четырёх до двух, а квоту HDD увеличили до 30 ГиБ. После ошибки Cloud Logging отключили отправку журналов управляющей плоскости. Обе реплики каждого сервиса работали на одной виртуальной машине. При отказе узла обе реплики стали бы недоступны.

После проверки кластер, образы, реестр, бакет, сервисные аккаунты и созданная группа безопасности удалены. Сеть default и её исходные подсети сохранены. Состояние Terraform после очистки пустое.

## Повторный запуск на Windows

**Облачные ресурсы тарифицируются.** Для просмотра результатов достаточно файлов выше. Перед новым развёртыванием проверьте бюджет, квоты, каталог и доступность подсети `default-ru-central1-a`. Потребуются Docker, Terraform 1.11.4, kubectl, авторизованный yc и две модели в release/ из [локального запуска](../../README.md#локальный-запуск). Все команды выполняются из корня в одном окне PowerShell. При ошибке остановитесь и проверьте уже созданные ресурсы.

### 1. Подготовка и план

```powershell
docker build --platform linux/amd64 -t scoring-backend:demo .
docker build --platform linux/amd64 -f frontend/Dockerfile -t scoring-frontend:demo .
$env:YC_CLOUD_ID = yc config get cloud-id
$env:TF_VAR_folder = yc config get folder-id
yc resource-manager folder get $env:TF_VAR_folder
$env:YC_TOKEN = yc iam create-token
$env:TF_VAR_admin_cidr = (Read-Host 'Ваш внешний IPv4 без маски') + '/32'
$env:TF_VAR_bucket = 'scoring-demo-' + [guid]::NewGuid().ToString('N')
terraform -chdir=infra/demo init
terraform -chdir=infra/demo validate
terraform -chdir=infra/demo plan
```

Убедитесь, что выбран отдельный каталог и план предусматривает один узел в группе `cpu`. Сохраните значения переменных `TF_VAR_*` для удаления ресурсов после проверки. Не публикуйте файлы состояния и токены.

После переноса конфигурации в `infra/demo` из неё исключили роль `logging.writer`, поскольку отправка журналов отключена. Для этой версии успешно выполнили `terraform validate` и `terraform plan`. План предусматривал создание 10 ресурсов без изменения и удаления существующих. Повторно инфраструктуру по этому плану не разворачивали.

### 2. Создание и публикация

Следующая команда создаёт ресурсы после подтверждения плана. Перед запуском ознакомьтесь с очисткой в конце страницы.

```powershell
terraform -chdir=infra/demo apply
$cluster = terraform -chdir=infra/demo output -raw cluster_id
$reg = terraform -chdir=infra/demo output -raw registry_id
$env:KUBECONFIG = Join-Path $PWD 'infra/demo/demo.kubeconfig'
yc managed-kubernetes cluster get-credentials $cluster --external --kubeconfig $env:KUBECONFIG --context-name scoring-demo
kubectl --context scoring-demo get nodes
```

Дождитесь Ready. Для входа временным токеном в Windows можно передать его напрямую через stdin Docker.

```powershell
$token = yc iam create-token
if ($LASTEXITCODE -or !$token) { throw 'Ошибка получения токена' }
try {
  $p = New-Object System.Diagnostics.Process
  $p.StartInfo.FileName = (Get-Command docker.exe).Source
  $p.StartInfo.Arguments = 'login --username iam --password-stdin cr.yandex'
  $p.StartInfo.UseShellExecute = $false
  $p.StartInfo.RedirectStandardInput = $true
  $p.StartInfo.CreateNoWindow = $true
  [void]$p.Start()
  $p.StandardInput.Write($token.Trim())
  $p.StandardInput.Close()
  $p.WaitForExit()
  if ($p.ExitCode) { throw 'Ошибка входа в реестр' }
} finally { Remove-Variable token }
foreach ($name in 'backend','frontend') {
  $image = "cr.yandex/$reg/${name}:demo"
  docker tag "scoring-${name}:demo" $image
  if ($LASTEXITCODE) { throw 'Ошибка тега' }
  docker push $image
  if ($LASTEXITCODE) { throw 'Ошибка публикации' }
}
docker logout cr.yandex
```

### 3. Развёртывание и проверка

```powershell
kubectl kustomize deploy/yc-demo | ForEach-Object { $_.Replace('REGISTRY_ID', $reg) } | Set-Content infra/demo/app.yaml -Encoding ascii
kubectl --context scoring-demo apply -f infra/demo/app.yaml
kubectl --context scoring-demo -n scoring-demo rollout status deployment/backend --timeout=180s
kubectl --context scoring-demo -n scoring-demo rollout status deployment/frontend --timeout=180s
kubectl --context scoring-demo -n scoring-demo get deployments,pods,svc
kubectl --context scoring-demo -n scoring-demo port-forward --address 127.0.0.1 svc/frontend 18081:8080
```

Откройте [интерфейс](http://127.0.0.1:18081) и рассчитайте прогноз. Проверьте метку окружения `yc-demo` в ответе. Для проверки FP32 из второго окна PowerShell в корне проекта выполните команду без заголовка X-Experiment-ID.

```powershell
Invoke-RestMethod http://127.0.0.1:18081/predict -Method Post -ContentType application/json -InFile tests/data/example_request.json
```

### 4. Удаление демо

Остановите туннель через Ctrl+C. В выделенном реестре удалите только образы демо, включая дочерние манифесты. Проверьте, что бакет пуст, включая версии объектов. Убедитесь, что план удаления относится только к этому стенду.

```powershell
terraform -chdir=infra/demo plan -destroy
terraform -chdir=infra/demo destroy
terraform -chdir=infra/demo state list
```

Если кластер уже остановлен, API может отклонить отдельное удаление группы узлов. В этом случае сверьте ID и состав выделенного кластера, удалите его целиком через консоль и повторите план удаления и destroy для остатка. Проверьте в каталоге ВМ, диски, IP, реестр, бакет, сетевые ресурсы и начисления в Billing. Существующая сеть default не управляется этим вариантом Terraform.
