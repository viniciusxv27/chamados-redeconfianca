/**
 * Importar a Esteira Vivo (o "Importar Esteira" da lista e da Validação na web): escolher o .xlsx (ANALÍTICO DE
 * VENDAS ou Base analítica – FIXA) → prévia sem gravar nada (formato, ORDENS, período, etapas e o status que
 * cada linha daria) → aplicar, que substitui a Esteira anterior e já cruza com a Base de Vendas.
 * Status e agendamento postos à mão continuam valendo (a importação não passa por cima).
 */
import * as DocumentPicker from 'expo-document-picker';
import { router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Aviso, COR_FIBRAS, dataBr, Secao } from '@/components/modulos/fibras/pecas';
import { Botao, Cartao, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useRecarregarFibras } from '@/hooks/modulos/fibras';
import { mensagemDoErro } from '@/services/api';
import { type ArquivoPlanilha, fibras, type PreviaEsteira } from '@/services/modulos/fibras';
import { numero } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

export default function ImportarEsteira() {
  const recarregar = useRecarregarFibras();
  const [arquivo, setArquivo] = useState<ArquivoPlanilha | null>(null);
  const [previa, setPrevia] = useState<PreviaEsteira | null>(null);
  const [ocupado, setOcupado] = useState<'' | 'ler' | 'aplicar'>('');
  const [erro, setErro] = useState('');
  const [feito, setFeito] = useState('');

  async function escolher() {
    const r = await DocumentPicker.getDocumentAsync({
      copyToCacheDirectory: true,
      type: ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', '*/*'],
    });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    const novo = { uri: a.uri, name: a.name, mimeType: a.mimeType };
    setArquivo(novo);
    setPrevia(null);
    setFeito('');
    setErro('');
    setOcupado('ler');
    try {
      setPrevia(await fibras.previaEsteira(novo));
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setOcupado('');
    }
  }

  function confirmar() {
    if (!arquivo || !previa) return;
    Alert.alert(
      'Importar a Esteira?',
      `${previa.formato}: ${numero(previa.ordens)} ORDEM(ns). Substitui a Esteira atual${previa.atual ? ` (${previa.atual.nome})` : ''} e já cruza com a Base de Vendas. Pode levar alguns minutos.`,
      [
        { text: 'Voltar', style: 'cancel' },
        { text: 'Importar', onPress: () => void aplicar() },
      ],
    );
  }

  async function aplicar() {
    if (!arquivo || !previa) return;
    setErro('');
    setOcupado('aplicar');
    try {
      const r = await fibras.aplicarEsteira(arquivo, previa.assinatura);
      recarregar();
      setFeito(r.mensagem);
      setPrevia(null);
      setArquivo(null);
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setOcupado('');
    }
  }

  return (
    <TelaModulo titulo="Importar Esteira" subtitulo="ANALÍTICO DE VENDAS ou Base analítica – FIXA">
      {feito ? (
        <Cartao style={{ padding: 16, gap: 10 }}>
          <View className="flex-row items-center gap-2">
            <Icone nome="checkmark-circle" tamanho={22} cor={estado.sucesso} />
            <Texto variante="titulo3">Esteira importada</Texto>
          </View>
          <Texto variante="corpo">{feito}</Texto>
          <Botao titulo="Ver a lista" icone="list-outline" variante="secundario" onPress={() => router.back()} />
        </Cartao>
      ) : null}

      <Cartao onPress={() => void escolher()} acessibilidade="Escolher a planilha" style={{ padding: 18, gap: 8, alignItems: 'center' }}>
        <Icone nome="document-attach-outline" tamanho={32} cor={COR_FIBRAS} />
        <Texto variante="corpoForte" className="text-center">
          {arquivo ? arquivo.name : 'Escolher o .xlsx da Esteira Vivo'}
        </Texto>
        <Texto variante="legenda" tom="fraco" className="text-center">
          Só .xlsx (no Excel: Salvar como → Pasta de Trabalho do Excel). Primeiro vem a prévia; nada é gravado até você importar.
        </Texto>
      </Cartao>

      {ocupado === 'ler' ? <Aviso texto="Lendo a planilha…" icone="hourglass-outline" cor={estado.info} /> : null}
      {erro ? <Aviso texto={erro} cor={estado.perigo} icone="alert-circle-outline" /> : null}

      {previa ? (
        <>
          <Secao titulo="Prévia" icone="eye-outline">
            <Texto variante="titulo3">{previa.formato}</Texto>
            <Texto variante="corpo">
              {`${numero(previa.ordens)} ORDEM(ns) em ${numero(previa.linhas)} linha(s) · ${numero(previa.lojas)} loja(s) (ADABAS)`}
            </Texto>
            {previa.periodo ? (
              <Texto variante="legenda" tom="suave">
                {`Criação das ORDENS: ${dataBr(previa.periodo.ini)} a ${dataBr(previa.periodo.fim)}`}
              </Texto>
            ) : null}
            {previa.ausentes.length ? (
              <Texto variante="legenda" style={{ color: estado.alerta }}>
                {`Colunas que não vieram (opcionais): ${previa.ausentes.join(', ')}`}
              </Texto>
            ) : null}
            {previa.atual ? (
              <Texto variante="legenda" tom="fraco">
                {`Substitui a Esteira atual: ${previa.atual.nome} (${numero(previa.atual.linhas)} linhas, ${dataHora(previa.atual.em)}${previa.atual.por ? `, ${previa.atual.por}` : ''}).`}
              </Texto>
            ) : null}
          </Secao>

          <Secao titulo="Status que a Esteira daria" icone="flag-outline">
            {previa.por_status.map((x) => (
              <View key={x.rotulo} className="flex-row justify-between gap-2" style={{ paddingVertical: 4 }}>
                <Texto variante="legenda" className="flex-1">
                  {x.rotulo}
                </Texto>
                <Texto variante="legenda" tom="suave">
                  {numero(x.n)}
                </Texto>
              </View>
            ))}
            <Texto variante="legenda" tom="fraco">
              Status e agendamento postos à mão não mudam.
            </Texto>
          </Secao>

          <Secao titulo="Etapas" icone="git-branch-outline">
            {previa.por_etapa.map((x) => (
              <View key={x.rotulo} className="flex-row justify-between gap-2" style={{ paddingVertical: 4 }}>
                <Texto variante="legenda" className="flex-1">
                  {x.rotulo}
                </Texto>
                <Texto variante="legenda" tom="suave">
                  {numero(x.n)}
                </Texto>
              </View>
            ))}
          </Secao>

          <Secao titulo="Primeiras linhas" icone="list-outline">
            {previa.amostra.map((a, i) => (
              <View key={`${a.ordem}-${i}`} style={{ paddingVertical: 4 }}>
                <Texto variante="corpoForte">{`ORDEM ${a.ordem || '—'}`}</Texto>
                <Texto variante="legenda" tom="suave">
                  {[a.data, a.adabas, a.vendedor, a.status || a.etapa].filter(Boolean).join(' · ')}
                </Texto>
              </View>
            ))}
          </Secao>

          <Botao titulo="Importar e cruzar" icone="cloud-upload-outline" carregando={ocupado === 'aplicar'} desativado={!!ocupado} onPress={confirmar} />
        </>
      ) : null}
    </TelaModulo>
  );
}
