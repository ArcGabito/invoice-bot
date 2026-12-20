{{- define "invoicebot.pod" -}}
{{- $v := .root.Values -}}
{{- $api := eq .role "api" -}}
{{- $migration := eq .role "migrate" -}}
automountServiceAccountToken: false
nodeSelector:
  kubernetes.io/os: linux
terminationGracePeriodSeconds: 120
{{- if $migration }}
restartPolicy: Never
{{- end }}
{{- with $v.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  fsGroup: 10001
  seccompProfile:
    type: RuntimeDefault
containers:
  - name: {{ .role }}
    image: {{ $v.image | quote }}
    args: {{ .args | toJson }}
    resources:
      {{- index $v.resources .role | toYaml | nindent 6 }}
    securityContext:
      allowPrivilegeEscalation: false
      capabilities:
        drop: ["ALL"]
    envFrom:
      - secretRef:
          name: {{ $v.runtimeSecret }}
    env:
      - name: INVOICEBOT_QUEUE_BACKEND
        value: redis
      - name: INVOICEBOT_AUTO_MIGRATE
        value: {{ $migration | quote }}
      {{- if $api }}
      - name: INVOICEBOT_SERVE_COOKIE_SECURE
        value: "true"
      - name: INVOICEBOT_FORWARDED_ALLOW_IPS
        value: {{ $v.trustedProxies | quote }}
      {{- if $v.bootstrapSecret }}
      - name: INVOICEBOT_BOOTSTRAP_TOKEN
        valueFrom:
          secretKeyRef:
            name: {{ $v.bootstrapSecret }}
            key: INVOICEBOT_BOOTSTRAP_TOKEN
      {{- end }}
    ports:
      - name: http
        containerPort: 8000
    readinessProbe:
      httpGet: {path: /readyz, port: http}
      periodSeconds: 15
      timeoutSeconds: 5
    livenessProbe:
      httpGet: {path: /healthz, port: http}
      initialDelaySeconds: 30
      periodSeconds: 30
      timeoutSeconds: 5
      {{- end }}
    volumeMounts:
      - name: data
        mountPath: /data
volumes:
  - name: data
    persistentVolumeClaim:
      claimName: {{ $v.dataClaim }}
{{- end -}}
