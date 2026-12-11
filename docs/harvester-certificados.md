# Instruções para o Harvester: coleta de certificados

Implemente a coleta de metadados de certificados para o KubeOptix Core AI,
mantendo compatibilidade com o contrato abaixo.

## 1. Escopo

Para cada namespace analisado, identifique certificados públicos presentes em
Secrets, ConfigMaps e Routes OpenShift. Registre cada certificado da cadeia como
uma entrada separada, com índice iniciado em `1`, preservando sua origem.

Os certificados dos ConfigMaps de plataforma com os nomes exatos
`openshift-service-ca.crt` e `kube-root-ca.crt` não fazem parte da avaliação de
certificados. Não exclua Secrets nem outros ConfigMaps apenas por terem nomes
semelhantes.

## 2. Segurança e privacidade

- Nunca salve ou registre chaves privadas, tokens, senhas, credenciais ou
  conteúdo completo de Secrets.
- Extraia apenas metadados públicos dos certificados. Não inclua PEM ou dados
  binários do certificado no JSON.
- Não invente valores. Use `null` ou omita campos opcionais quando indisponíveis.
- Registre falhas e limitações da coleta sem expor dados sensíveis.
- Uma impressão digital SHA-256 não é o algoritmo de assinatura do certificado.

## 3. Local de gravação

Grave um snapshot JSON por namespace e execução em:

```text
<KUBEOPTIX_METADATA_DIR>/<namespace>/resources/quantum-metadata/run-<identificador>/evidence.json
```

Exemplo:

```text
data/metadados/minha-aplicacao/resources/quantum-metadata/run-20261211-150000/evidence.json
```

O diretório `run-<identificador>` deve ser único por execução. Grave o arquivo
de forma atômica para evitar que o analisador leia JSON incompleto.

O analisador seleciona o snapshot com o maior `collected_at`. Empates no horário
mais recente ou qualquer snapshot inválido impedem a seleção. Valide todos os
snapshots mantidos e não reutilize timestamps.

## 4. Formato JSON

Use `schema_version: 3`. Mantenha nomes e tipos dos campos como no exemplo:

```json
{
  "schema_version": 3,
  "namespace": "minha-aplicacao",
  "collected_at": "2026-12-11T15:00:00Z",
  "certificate_evidence": {
    "status": "collected",
    "certificates": [
      {
        "namespace": "minha-aplicacao",
        "resource": "secrets/api-tls",
        "key": "tls.crt",
        "certificate_index": 1,
        "subject": "CN=api.example.com",
        "issuer": "CN=Example CA",
        "serial": "01AB",
        "not_before": "2026-01-01T00:00:00Z",
        "not_after": "2027-01-01T00:00:00Z",
        "sha256_fingerprint": "AA:BB:CC",
        "certificate_format": "PEM",
        "public_key_oid": "1.2.840.113549.1.1.1",
        "signature_algorithm_oid": "1.2.840.113549.1.1.11",
        "cryptographic_metadata": {
          "public_key_algorithm": "RSA",
          "public_key_size": 2048,
          "named_curve": null,
          "signature_algorithm": "sha256WithRSAEncryption",
          "signature_hash_algorithm": "SHA-256"
        },
        "chain_metadata": {
          "is_self_signed": false,
          "chain_validation_status": "unknown"
        },
        "extensions": {
          "subject_alternative_name": {
            "value": ["DNS:api.example.com"]
          },
          "basic_constraints": {
            "value": ["CA:FALSE"]
          },
          "key_usage": {
            "value": ["Digital Signature"]
          },
          "extended_key_usage": {
            "value": ["TLS Web Server Authentication"]
          }
        }
      }
    ]
  },
  "limitations": []
}
```

Os valores acima são exemplos, não dados a serem reutilizados.

### Campos obrigatórios

- No snapshot: `schema_version`, `namespace`, `collected_at` e
  `certificate_evidence.status`.
- Por certificado: `namespace`, `resource`, `key` e `certificate_index`.
- `collected_at` deve ser ISO 8601 com fuso horário, preferencialmente UTC.
- O namespace de cada certificado deve ser igual ao do snapshot.
- Use `resource` no formato `secrets/<nome>`, `configmaps/<nome>` ou
  `routes/<nome>`.
- `key` identifica a chave original do recurso, por exemplo `tls.crt` ou
  `certificate`.

Colete, sempre que disponíveis, todos os demais campos do exemplo, inclusive
datas, algoritmos de **chave pública e assinatura separadamente**, tamanho da
chave, curva, emissor, sujeito, serial, fingerprint e SANs. Os algoritmos e
datas são necessários para as classificações de ciclo de vida, risco e
resistência quântica.

Para a cadeia, informe `chain_validation_status: "verified"` somente após
validação real; use `"invalid"` ou `"failed"` para falha comprovada e
`"unknown"` quando não verificada. Não confunda certificado autoassinado com
cadeia validada.

## 5. Estados e erros

- Coleta concluída: `status: "collected"`, inclusive com `certificates: []` se
  nenhum certificado for encontrado.
- Coleta não realizada: `status: "not_collected"` e obrigatoriamente
  `certificates: []`.
- Se a coleta for parcial, informe as lacunas em `limitations` e nos
  diagnósticos do Harvester; não apresente o inventário como completo. O
  contrato atual não possui um status específico para coleta parcial, e essas
  limitações não são necessariamente exibidas na seção de certificados.
- O analisador não combina certificados de snapshots diferentes e não usa
  arquivos antigos como fallback quando existe um snapshot selecionado com
  `not_collected`.

## 6. Relação com workloads e TLS

Continue coletando os manifests de workloads e suas referências por nome aos
Secrets nos diretórios habituais do assessment. O relatório usa essas referências
para associar Secrets a workloads quando possível; não é necessário salvar o
conteúdo dos Secrets.

Se houver sondagem TLS autorizada, registre seus resultados separadamente em
`routes` e `tls_probe_summary`, indicando protocolo, cifra, troca de chaves,
status e erros observados. Não trate uma única conexão como comprovação de
compatibilidade completa ou prontidão pós-quântica.

## 7. Validação de aceite

Crie testes que confirmem:

1. Leitura do arquivo no caminho exato acima e seleção do snapshot mais recente.
2. Certificados de Secret, ConfigMap e Route, inclusive múltiplos membros de cadeia.
3. Datas, algoritmos, tamanho de chave, curva e SANs chegando ao analisador.
4. Coleta vazia, não realizada, parcial e erro de leitura sem dados inventados.
5. Exclusão apenas dos dois ConfigMaps de plataforma indicados.
6. Nenhuma chave privada, credencial ou conteúdo completo de Secret nos arquivos
   ou logs.
7. Compatibilidade com o parser atual e preservação dos demais artefatos coletados.

Para detalhes de ingestão e precedência, consulte
[Certificate metadata](./api.md#certificate-metadata).
