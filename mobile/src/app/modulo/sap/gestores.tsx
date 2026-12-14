/** Acessos e gestores da Visão SAP (só o SUPERADMIN): quem vê a auditoria, quem gere e a leitura automática. */
import { useMemo, useState } from 'react';
import { Alert, FlatList, View } from 'react-native';

import { Interruptor } from '@/components/modulos/mercadinho/formulario';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Cartao, EsqueletoLista, EstadoErro, EstadoVazio, Segmentado, Tela, Texto } from '@/components/ui';
import { useGestoresSap, useSalvarGestores } from '@/hooks/modulos/sap';
import { mensagemDoErro } from '@/services/api';
import type { AgendaSap } from '@/services/modulos/sap';
import { dataHora } from '@/utils/formatar';

const semAcento = (t: string) =>
  t
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();

function Agenda({ agenda }: { agenda: AgendaSap }) {
  const salvar = useSalvarGestores();
  const [ativo, setAtivo] = useState(agenda.ativo);
  const [horas, setHoras] = useState(String(agenda.intervalo_horas));
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <Interruptor rotulo="Ler o SAP automaticamente" ajuda={agenda.ativo && agenda.proxima ? `Próxima por volta de ${dataHora(agenda.proxima)}` : 'A primeira visita ao portal depois do intervalo dispara a leitura.'} valor={ativo} aoMudar={setAtivo} />
      <Campo rotulo="A cada (horas, de 1 a 24)" value={horas} onChangeText={(t) => setHoras(t.replace(/\D/g, '').slice(0, 2))} keyboardType="number-pad" />
      <Botao
        titulo="Salvar a leitura"
        tamanho="sm"
        carregando={salvar.isPending}
        desativado={!(Number(horas) >= 1 && Number(horas) <= 24)}
        onPress={() => salvar.mutate({ secao: 'agenda', ativo, intervalo_horas: Number(horas) }, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })}
      />
    </Cartao>
  );
}

export default function GestoresSap() {
  const q = useGestoresSap();
  const salvar = useSalvarGestores();
  const [secao, setSecao] = useState<'acessos' | 'gestores'>('acessos');
  const [busca, setBusca] = useState('');
  const d = q.data;
  const marcado = secao === 'acessos' ? 'acesso' : 'gestor';
  const pessoas = useMemo(() => {
    const termos = semAcento(busca).split(/\s+/).filter(Boolean);
    const lista = (d?.pessoas ?? []).filter((p) => {
      const alvo = semAcento(`${p.nome} ${p.setor ?? ''}`);
      return termos.every((t) => alvo.includes(t));
    });
    return [...lista.filter((p) => p[marcado]), ...lista.filter((p) => !p[marcado])];
  }, [d, busca, marcado]);

  return (
    <Tela>
      <BarraDetalhe />
      <FlatList
        data={pessoas}
        keyExtractor={(p) => String(p.id)}
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 10 }}
        ListHeaderComponent={
          <View style={{ marginHorizontal: -20 }}>
            <CabecalhoGrande titulo="Acessos e gestores" subtitulo="Visão SAP" />
            {d ? (
              <View style={{ paddingHorizontal: 20, gap: 14 }}>
                <Agenda key={`${d.agenda.ativo}-${d.agenda.intervalo_horas}`} agenda={d.agenda} />
                <Segmentado
                  opcoes={[
                    { valor: 'acessos', rotulo: 'Quem acessa' },
                    { valor: 'gestores', rotulo: 'Gestores' },
                  ]}
                  valor={secao}
                  aoMudar={setSecao}
                />
                <Texto variante="legenda" tom="suave">
                  {secao === 'acessos'
                    ? 'Entram na auditoria, no painel e na Renova e veem a rede inteira. O estoque já é de todos; o SUPERADMIN entra sem estar marcado.'
                    : 'Veem a auditoria da rede, atualizam do SAP, publicam versões da Automação e são avisados a cada linha resolvida.'}
                </Texto>
                <Campo icone="search" placeholder="Nome ou loja" value={busca} onChangeText={setBusca} autoCorrect={false} />
              </View>
            ) : null}
          </View>
        }
        renderItem={({ item: p }) => (
          <Cartao style={{ padding: 14 }}>
            <Interruptor
              rotulo={p.nome}
              ajuda={[p.hierarquia, p.setor].filter(Boolean).join(' · ')}
              valor={p[marcado]}
              aoMudar={(liberar) => {
                if (!salvar.isPending) salvar.mutate({ secao, pessoa: p.id, liberar }, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
              }}
            />
          </Cartao>
        )}
        ListEmptyComponent={
          q.isPending ? <EsqueletoLista quantos={5} /> : q.isError ? <EstadoErro mensagem={mensagemDoErro(q.error)} aoTentar={() => void q.refetch()} /> : <EstadoVazio icone="person-outline" titulo="Ninguém encontrado" />
        }
      />
    </Tela>
  );
}
