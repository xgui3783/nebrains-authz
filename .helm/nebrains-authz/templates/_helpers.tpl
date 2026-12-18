{{/* Base name */}}
{{- define "nebrains-authz.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Fully qualified app name */}}
{{- define "nebrains-authz.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "nebrains-authz.authz.fullname" -}}
{{- printf "%s-authz" (include "nebrains-authz.fullname" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "nebrains-authz.oauth2proxy.fullname" -}}
{{- printf "%s-oauth2-proxy" (include "nebrains-authz.fullname" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Secret name: existing one, or the chart-managed one */}}
{{- define "nebrains-authz.secretName" -}}
{{- if .Values.oauth2Proxy.existingSecret -}}
{{- .Values.oauth2Proxy.existingSecret -}}
{{- else -}}
{{- printf "%s-secret" (include "nebrains-authz.fullname" .) -}}
{{- end -}}
{{- end -}}

{{/* Common labels */}}
{{- define "nebrains-authz.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/name: {{ include "nebrains-authz.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
{{- end -}}

{{/* Selector labels for a component (pass a dict: root + component) */}}
{{- define "nebrains-authz.selectorLabels" -}}
app.kubernetes.io/name: {{ include "nebrains-authz.name" .root }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{/* Public base URL for the login endpoints, e.g. https://host/prefix */}}
{{- define "nebrains-authz.authBaseUrl" -}}
{{- printf "https://%s%s" .Values.host .Values.authPathPrefix -}}
{{- end -}}
