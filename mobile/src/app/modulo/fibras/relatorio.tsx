/**
 * Relatório de Fibras (o /fibras/relatorio/ da web, mesma conta: views.contexto_relatorio): situações com
 * quantidade, receita e %, cancelados × instalados, "Não localizada" venda a venda, motivos de cancelamento
 * e os 5 vendedores com mais receita. Sem período = tudo, como na web.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Indicador, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { CampoDataBr, corDaCategoria, isoDeBr, Secao } from '@/components/modulos/fibras/pecas';
import { Botao, Chip, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useRelatorioFibras } from '@/hooks/modulos/fibras';
import { useCores } from '@/providers/tema';
import { numero, reais } from '@/utils/dinheiro';

function mesAtual() {
  const h = new Date();
  const ini = new Date(h.getFullYear(), h.getMonth(), 1);
  const fim = new Date(h.getFullYear(), h.getMonth() + 1, 0);
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return { de: iso(ini), ate: iso(fim) };
}

export default function RelatorioFibras() {
  const cores = useCores();
  const [periodo, setPeriodo] = useState<{ de?: string; ate?: string }>(mesAtual());
  const [deBr, setDeBr] = useState('');
  const [ateBr, setAteBr] = useState('');
  const [escolher, setEscolher] = useState(false);
  const rel = useRelatorioFibras(periodo.de, periodo.ate);
  const r = rel.data;
  const maior = Math.max(1, ...(r?.blocos.map((b) => b.n) ?? [1]));

  function aplicar() {
    const de = isoDeBr(deBr);
    const ate = isoDeBr(ateBr);
    if ((deBr && !de) || (ateBr && !ate)) {
      Alert.alert('Período', 'Use datas no formato DD/MM/AAAA.');
      return;
    }
    setPeriodo({ de, ate });
  }

  return (
    <TelaModulo
      titulo="Relatório"
      subtitulo={r ? r.periodo.rotulo : 'Fibras'}
      esqueleto="painel"
      carregando={rel.isPending}
      erro={rel.isError && !r ? rel.error : undefined}
      aoAtualizar={() => void rel.refetch()}
      atualizando={rel.isRefetching}>
      <View className="flex-row flex-wrap gap-2">
        <Chip rotulo="Este mês" ativo={!escolher && periodo.de === mesAtual().de} onPress={() => { setEscolher(false); setPeriodo(mesAtual()); }} />
        <Chip rotulo="Tudo" ativo={!escolher && !periodo.de && !periodo.ate} onPress={() => { setEscolher(false); setPeriodo({}); }} />
        <Chip rotulo="Escolher" ativo={escolher} onPress={() => setEscolher(true)} />
      </View>
      {escolher ? (
        <View className="gap-2">
          <View className="flex-row gap-3">
            <View style={{ flex: 1 }}>
              <CampoDataBr rotulo="De" valor={deBr} aoMudar={setDeBr} />
            </View>
            <View style={{ flex: 1 }}>
              <CampoDataBr rotulo="Até" valor={ateBr} aoMudar={setAteBr} />
            </View>
          </View>
          <Botao titulo="Aplicar" tamanho="sm" variante="secundario" onPress={aplicar} />
        </View>
      ) : null}
      {r ? (
        <View className="gap-5" style={{ opacity: rel.isPlaceholderData ? 0.5 : 1 }}>
          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Vendas" valor={numero(r.total)} detalhe={reais(r.receita_total)} icone="git-network-outline" />
            <Indicador rotulo="Instaladas" valor={numero(r.instalados.n)} detalhe={`${r.instalados.percentual}% · ${reais(r.instalados.receita)}`} icone="checkmark-circle-outline" cor={estado.sucesso} />
            <Indicador rotulo="Canceladas" valor={numero(r.cancelados.n)} detalhe={`${r.cancelados.percentual}% · ${reais(r.cancelados.receita)}`} icone="close-circle-outline" cor={estado.perigo} />
            <Indicador rotulo="Não localizadas" valor={numero(r.nao_localizados.n)} detalhe={`${r.nao_localizados.percentual}% · ${reais(r.nao_localizados.receita)}`} icone="help-circle-outline" cor="#6B7280" />
          </View>

          <Secao titulo="Por situação" icone="stats-chart-outline">
            {r.blocos.map((b) => (
              <View key={b.chave} style={{ gap: 4, paddingVertical: 4 }}>
                <View className="flex-row justify-between gap-2">
                  <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                    {b.rotulo}
                  </Texto>
                  <Texto variante="legenda" tom="suave">
                    {`${numero(b.n)} · ${b.percentual}% · ${reais(b.receita)}`}
                  </Texto>
                </View>
                <View style={{ height: 6, borderRadius: 3, backgroundColor: cores.superficie3 }}>
                  <View style={{ height: 6, borderRadius: 3, width: `${(b.n / maior) * 100}%`, backgroundColor: corDaCategoria(b.chave) }} />
                </View>
              </View>
            ))}
          </Secao>

          {r.top_vendedores.length ? (
            <Secao titulo="Top vendedores (receita)" icone="trophy-outline">
              {r.top_vendedores.map((v) => (
                <LinhaValor key={v.vendedor} rotulo={`${v.vendedor} · ${v.n}`} valor={reais(v.receita)} />
              ))}
            </Secao>
          ) : null}

          {r.motivos.length ? (
            <Secao titulo="Motivos de cancelamento" icone="chatbox-ellipses-outline">
              {r.motivos.map((m, i) => (
                <LinhaValor key={i} rotulo={m.motivo} valor={numero(m.n)} />
              ))}
            </Secao>
          ) : null}

          {r.nao_localizados.itens.length ? (
            <Secao titulo="Não localizadas" icone="help-circle-outline">
              {r.nao_localizados.itens.map((x) => (
                <LinhaValor key={x.venda} rotulo={`${x.venda} · ${x.vendedor}`} valor={x.pdv} />
              ))}
            </Secao>
          ) : null}
        </View>
      ) : null}
    </TelaModulo>
  );
}
