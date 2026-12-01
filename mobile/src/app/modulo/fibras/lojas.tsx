/**
 * Correspondência de lojas da Validação (FILIAL da Base de Vendas → ADABAS da Esteira), como na
 * /fibras/validacao/ da web: escolher o ADABAS de cada FILIAL e salvar (recruza se já houve cruzamento).
 * Também lista os ADABAS da Esteira que ainda não têm FILIAL.
 */
import { useMemo, useState } from 'react';
import { Alert, Modal, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Secao } from '@/components/modulos/fibras/pecas';
import { BarraDetalhe, Botao, Campo, Cartao, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useRecarregarFibras, useValidacao } from '@/hooks/modulos/fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { fibras } from '@/services/modulos/fibras';

export default function LojasValidacao() {
  const cores = useCores();
  const est = useValidacao();
  const recarregar = useRecarregarFibras();
  const e = est.data;
  const [mudancas, setMudancas] = useState<Record<string, string>>({});
  const [escolhendo, setEscolhendo] = useState<string | null>(null);
  const [busca, setBusca] = useState('');
  const [salvando, setSalvando] = useState(false);
  const pdvDe = useMemo(() => Object.fromEntries((e?.opcoes_lojas ?? []).map((o) => [o.adabas, o.pdv])), [e?.opcoes_lojas]);

  async function salvar() {
    setSalvando(true);
    try {
      const r = await fibras.salvarLojas(mudancas);
      setMudancas({});
      recarregar();
      Alert.alert('Pronto', r.mensagem);
    } catch (err) {
      Alert.alert('Não deu certo', mensagemDoErro(err));
    } finally {
      setSalvando(false);
    }
  }

  const n = Object.keys(mudancas).length;
  const termo = busca.trim().toLowerCase();
  const opcoes = (e?.opcoes_lojas ?? []).filter((o) => !termo || `${o.adabas} ${o.pdv}`.toLowerCase().includes(termo));

  return (
    <TelaModulo
      titulo="Lojas"
      subtitulo="FILIAL → ADABAS"
      carregando={est.isPending}
      erro={est.isError && !e ? est.error : undefined}
      aoAtualizar={() => void est.refetch()}
      atualizando={est.isRefetching}>
      {e ? (
        <>
          {n ? <Botao titulo={`Salvar ${n} mudança(s)`} icone="save-outline" carregando={salvando} onPress={() => void salvar()} /> : null}
          {e.fora_go.length ? (
            <Secao titulo="ADABAS da Esteira sem FILIAL" icone="alert-circle-outline">
              <Texto variante="legenda" tom="suave">
                {e.fora_go.map((f) => (f.pdv ? `${f.adabas} (${f.pdv})` : f.adabas)).join(', ')}
              </Texto>
            </Secao>
          ) : null}
          <Secao titulo="Filiais da Base de Vendas" icone="storefront-outline" semCartao>
            {e.lojas.map((l) => {
              const valor = l.filial in mudancas ? mudancas[l.filial] : l.adabas;
              return (
                <Cartao key={l.filial} onPress={() => setEscolhendo(l.filial)} acessibilidade={`Escolher ADABAS de ${l.filial}`} style={{ padding: 12, gap: 2 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.filial}
                    </Texto>
                    <Icone nome="create-outline" tamanho={16} cor={cores.texto3} />
                  </View>
                  <Texto variante="legenda" style={{ color: valor ? cores.texto2 : estado.alerta }}>
                    {valor ? `${valor}${pdvDe[valor] ? ` · ${pdvDe[valor]}` : ''}` : 'Sem correspondência'}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">
                    {l.filial in mudancas ? 'Mudança não salva' : l.origem}
                  </Texto>
                </Cartao>
              );
            })}
          </Secao>
          <Modal visible={escolhendo !== null} animationType="slide" onRequestClose={() => setEscolhendo(null)}>
            <Tela>
              <BarraDetalhe titulo={escolhendo ?? ''} direita={<Botao titulo="Fechar" variante="fantasma" tamanho="sm" onPress={() => setEscolhendo(null)} />} />
              <View style={{ paddingHorizontal: 16, gap: 10, flex: 1 }}>
                <Campo icone="search-outline" placeholder="Buscar ADABAS ou loja" value={busca} onChangeText={setBusca} />
                <ScrollView contentContainerStyle={{ gap: 6, paddingBottom: 40 }}>
                  {[{ adabas: '', pdv: 'Sem correspondência' }, ...opcoes].map((o) => (
                    <Pressionavel
                      key={o.adabas || '-'}
                      onPress={() => {
                        if (escolhendo) setMudancas({ ...mudancas, [escolhendo]: o.adabas });
                        setEscolhendo(null);
                        setBusca('');
                      }}
                      style={{ padding: 12, borderRadius: 12, backgroundColor: cores.superficie }}>
                      <Texto variante="corpoForte">{o.adabas || '—'}</Texto>
                      {o.pdv ? (
                        <Texto variante="legenda" tom="suave">
                          {o.pdv}
                        </Texto>
                      ) : null}
                    </Pressionavel>
                  ))}
                </ScrollView>
              </View>
            </Tela>
          </Modal>
        </>
      ) : null}
    </TelaModulo>
  );
}
