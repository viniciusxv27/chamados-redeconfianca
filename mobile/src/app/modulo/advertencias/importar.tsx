/**
 * Importar a planilha modelo de advertências (/advertencias/importar/ da web): manda o .xlsx, vê a prévia (nada
 * gravado), marca as linhas e importa só as marcadas. Repetida ou com erro nasce desmarcada e não entra.
 * A reincidência não é lida da planilha: o portal calcula pelo histórico.
 */
import * as DocumentPicker from 'expo-document-picker';
import { router, type Href } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { VERMELHO_ADV } from '@/components/modulos/advertencias/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Cartao, Icone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAplicarPlanilhaAdv } from '@/hooks/modulos/advertencias';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { advertencias, type PreviaPlanilha } from '@/services/modulos/advertencias';

export default function ImportarAdvertencias() {
  const cores = useCores();
  const [previa, setPrevia] = useState<PreviaPlanilha | null>(null);
  const [marcadas, setMarcadas] = useState<Record<number, boolean>>({});
  const [lendo, setLendo] = useState(false);
  const [erro, setErro] = useState('');
  const aplicar = useAplicarPlanilhaAdv();

  async function escolher() {
    const r = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, type: ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/vnd.ms-excel.sheet.macroEnabled.12', '*/*'] });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    setErro('');
    setLendo(true);
    try {
      const p = await advertencias.lerPlanilha({ uri: a.uri, name: a.name, mimeType: a.mimeType });
      setPrevia(p);
      setMarcadas(Object.fromEntries(p.linhas.map((l) => [l.linha, l.marcada])));
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setLendo(false);
    }
  }

  const escolhidas = previa ? previa.linhas.filter((l) => marcadas[l.linha] && !l.erro).map((l) => l.linha) : [];

  function importar() {
    if (!previa || !escolhidas.length) return;
    Alert.alert(`Importar ${escolhidas.length} advertência(s)?`, 'Entram no módulo como "Importada da planilha".', [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Importar',
        onPress: () =>
          aplicar.mutate(
            { token: previa.token, linhas: escolhidas },
            {
              onSuccess: (r) => {
                Alert.alert('Advertências', r.mensagem);
                router.replace('/modulo/advertencias' as Href);
              },
              onError: (e) => setErro(mensagemDoErro(e)),
            },
          ),
      },
    ]);
  }

  return (
    <TelaModulo titulo="Importar planilha" subtitulo="Planilha modelo do DP (aba Advertências)">
      <Cartao style={{ padding: 16, gap: 10 }}>
        <Texto variante="legenda" tom="suave">
          Colunas: GESTOR QUE APLICOU, EM QUEM, LOJA / FILIAL, QUANDO, MOTIVO, TIPO, SITUAÇÃO e OBSERVAÇÕES. Primeiro aparece a prévia; nada é gravado até você confirmar.
        </Texto>
        <Botao titulo={previa ? 'Escolher outra planilha' : 'Escolher a planilha (.xlsx)'} icone="document-outline" variante={previa ? 'secundario' : 'primario'} carregando={lendo} onPress={() => void escolher()} />
      </Cartao>
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      {previa ? (
        <>
          <View className="flex-row flex-wrap gap-2">
            <Selo texto={`${previa.resumo.total} linha(s)`} cor={VERMELHO_ADV} />
            <Selo texto={`${previa.resumo.novas} nova(s)`} cor={estado.sucesso} />
            {previa.resumo.repetidas ? <Selo texto={`${previa.resumo.repetidas} já no portal`} cor={estado.alerta} /> : null}
            {previa.resumo.erros ? <Selo texto={`${previa.resumo.erros} com erro`} cor={estado.perigo} /> : null}
            {previa.resumo.sem_cadastro ? <Selo texto={`${previa.resumo.sem_cadastro} sem cadastro`} cor="#6B7280" /> : null}
          </View>
          {previa.aviso ? (
            <Texto variante="legenda" tom="suave">
              {previa.aviso}
            </Texto>
          ) : null}
          {previa.linhas.map((l) => {
            const marcada = !!marcadas[l.linha] && !l.erro;
            return (
              <Pressionavel key={l.linha} disabled={!!l.erro} onPress={() => setMarcadas((m) => ({ ...m, [l.linha]: !m[l.linha] }))} accessibilityRole="checkbox" accessibilityState={{ checked: marcada }}>
                <Cartao style={{ padding: 14, gap: 6, opacity: l.erro ? 0.6 : 1 }}>
                  <View className="flex-row items-center gap-2">
                    <Icone nome={marcada ? 'checkbox' : 'square-outline'} tamanho={22} cor={marcada ? VERMELHO_ADV : cores.texto3} />
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.cadastro_nome || l.colaborador_nome || 'Sem nome'}
                    </Texto>
                    <Texto variante="legenda" tom="fraco">
                      {`linha ${l.linha}`}
                    </Texto>
                  </View>
                  <Texto variante="legenda" tom="suave">
                    {[l.quando_br || '—', l.motivo_texto, l.tipo_nome, l.status_nome, l.loja].filter(Boolean).join(' · ')}
                  </Texto>
                  {l.gestor_nome ? (
                    <Texto variante="legenda" tom="fraco">
                      {`Aplicada por ${l.gestor_nome}`}
                    </Texto>
                  ) : null}
                  {l.erro ? (
                    <Texto variante="legenda" tom="perigo">
                      {l.erro}
                    </Texto>
                  ) : l.repetida ? (
                    <Texto variante="legenda" style={{ color: estado.alerta }}>
                      Já existe no portal (mesma pessoa, data e motivo).
                    </Texto>
                  ) : !l.colaborador_id ? (
                    <Texto variante="legenda" tom="fraco">
                      Não achei no cadastro: entra com o nome da planilha.
                    </Texto>
                  ) : null}
                </Cartao>
              </Pressionavel>
            );
          })}
          <Botao titulo={`Importar ${escolhidas.length} marcada(s)`} icone="cloud-upload-outline" desativado={!escolhidas.length} carregando={aplicar.isPending} onPress={importar} />
        </>
      ) : null}
    </TelaModulo>
  );
}
