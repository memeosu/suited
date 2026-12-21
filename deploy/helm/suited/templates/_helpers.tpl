{{- define "suited.labels" -}}
app.kubernetes.io/name: suited
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end }}

{{/* Labels a component's pods are selected by: never change these on an installed release. */}}
{{- define "suited.selector" -}}
app.kubernetes.io/name: suited
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "suited.name" -}}
{{ .root.Release.Name }}-{{ .component }}
{{- end }}

{{- define "suited.coachSecret" -}}
{{ .Values.coach.existingSecret | default (printf "%s-coach" .Release.Name) }}
{{- end }}

{{/* Runs as the image's own unprivileged user, with no way to gain more. */}}
{{- define "suited.securityContext" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
{{- end }}
