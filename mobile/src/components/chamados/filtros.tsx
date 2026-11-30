/**
 * Filtros da lista de chamados — os da tela /tickets/ da web: setor, categoria, prioridade,
 * etiquetas (todas as marcadas), período e, para SUPERVISOR para cima, "sem responsável" e
 * "atrasados". Exportar planilha e o histórico completo abrem a página do portal dentro do app.
 */
import { useState } from 'react';
import { View } from 'react-native';

import { Botao, Chip, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useOpcoesChamados } from '@/hooks/consultas';
import type { FiltroChamados } from '@/services/portal';
import type { Prioridade } from '@/services/tipos';
import { abrirNoPortal } from '@/utils/links';

import { Alternar, Folha } from './folha';

export type FiltrosExtras = Pick<FiltroChamados, 'setor' | 'categoria' | 'prioridade' | 'tags' | 'de' | 'ate' | 'responsavel' | 'atrasados'>;

export function contarFiltros(f: FiltrosExtras) {
  return [f.setor, f.categoria, f.prioridade, f.tags, f.de || f.ate, f.responsavel, f.atrasados].filter(Boolean).length;
}

const PERIODOS = [
  { valor: 'hoje', rotulo: 'Hoje', dias: 0 },
  { valor: '7', rotulo: '7 dias', dias: 7 },
  { valor: '30', rotulo: '30 dias', dias: 30 },
  { valor: '90', rotulo: '90 dias', dias: 90 },
];

function isoDia(d: Date) {
  const mes = String(d.getMonth() + 1).padStart(2, '0');
  const dia = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${mes}-${dia}`;
}

export function FiltrosChamados({ aberta, aoFechar, valor, aoAplicar }: { aberta: boolean; aoFechar: () => void; valor: FiltrosExtras; aoAplicar: (f: FiltrosExtras) => void }) {
  const opcoes = useOpcoesChamados();
  const [f, setF] = useState<FiltrosExtras>(valor);
  const [periodo, setPeriodo] = useState<string | null>(null);
  const [abertaAntes, setAbertaAntes] = useState(aberta);
  if (aberta !== abertaAntes) {
    setAbertaAntes(aberta);
    if (aberta) setF(valor);
  }
  const tags = (f.tags ?? '').split(',').filter(Boolean).map(Number);
  const categorias = (opcoes.data?.categorias ?? []).filter((c) => !f.setor || c.setor_id === f.setor);

  function escolherPeriodo(p: (typeof PERIODOS)[number] | null) {
    setPeriodo(p?.valor ?? null);
    if (!p) return setF((x) => ({ ...x, de: undefined, ate: undefined }));
    const hoje = new Date();
    const inicio = new Date();
    inicio.setDate(hoje.getDate() - p.dias);
    setF((x) => ({ ...x, de: isoDia(inicio), ate: isoDia(hoje) }));
  }

  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Filtros"
      acao={{
        titulo: 'Aplicar',
        onPress: () => {
          aoAplicar(f);
          aoFechar();
        },
      }}>
      <Seletor
        rotulo="Setor"
        placeholder="Todos os setores"
        itens={[{ id: -1, nome: 'Todos os setores' }, ...(opcoes.data?.setores ?? [])]}
        valor={f.setor ?? -1}
        carregando={opcoes.isPending}
        aoEscolher={(id) => setF((x) => ({ ...x, setor: id === -1 ? undefined : id, categoria: undefined }))}
      />
      <Seletor
        rotulo="Categoria"
        placeholder="Todas as categorias"
        itens={[{ id: -1, nome: 'Todas as categorias' }, ...categorias]}
        valor={f.categoria ?? -1}
        aoEscolher={(id) => setF((x) => ({ ...x, categoria: id === -1 ? undefined : id }))}
      />
      <View style={{ gap: 8 }}>
        <Texto variante="legenda" tom="suave">
          Prioridade
        </Texto>
        <View className="flex-row flex-wrap gap-2">
          <Chip rotulo="Todas" ativo={!f.prioridade} onPress={() => setF((x) => ({ ...x, prioridade: undefined }))} />
          {(opcoes.data?.prioridades ?? []).map((p) => (
            <Chip key={p.valor} rotulo={p.rotulo} ativo={f.prioridade === p.valor} onPress={() => setF((x) => ({ ...x, prioridade: p.valor as Prioridade }))} />
          ))}
        </View>
      </View>
      {(opcoes.data?.etiquetas ?? []).length ? (
        <View style={{ gap: 8 }}>
          <Texto variante="legenda" tom="suave">
            Etiquetas (o chamado precisa ter todas as marcadas)
          </Texto>
          <View className="flex-row flex-wrap gap-2">
            {(opcoes.data?.etiquetas ?? []).map((t) => {
              const ativa = tags.includes(t.id);
              return (
                <Chip
                  key={t.id}
                  rotulo={t.nome}
                  ativo={ativa}
                  onPress={() => {
                    const nova = ativa ? tags.filter((x) => x !== t.id) : [...tags, t.id];
                    setF((x) => ({ ...x, tags: nova.length ? nova.join(',') : undefined }));
                  }}
                />
              );
            })}
          </View>
        </View>
      ) : null}
      <View style={{ gap: 8 }}>
        <Texto variante="legenda" tom="suave">
          Aberto nos últimos
        </Texto>
        <View className="flex-row flex-wrap gap-2">
          <Chip rotulo="Qualquer data" ativo={!f.de && !f.ate} onPress={() => escolherPeriodo(null)} />
          {PERIODOS.map((p) => (
            <Chip key={p.valor} rotulo={p.rotulo} ativo={periodo === p.valor && !!f.de} onPress={() => escolherPeriodo(p)} />
          ))}
        </View>
      </View>
      {opcoes.data?.filtros_avancados ? (
        <View>
          <Alternar rotulo="Sem responsável" valor={f.responsavel === 'sem'} aoMudar={(v) => setF((x) => ({ ...x, responsavel: v ? 'sem' : undefined }))} />
          <Alternar rotulo="Só os atrasados" valor={f.atrasados === '1'} aoMudar={(v) => setF((x) => ({ ...x, atrasados: v ? '1' : undefined }))} />
        </View>
      ) : null}
      <Botao titulo="Limpar filtros" variante="secundario" icone="refresh" onPress={() => setF({})} />
      {opcoes.data ? (
        <View className="flex-row gap-2">
          <Botao titulo="Exportar planilha" variante="fantasma" icone="download-outline" larguraTotal={false} onPress={() => (aoFechar(), void abrirNoPortal(opcoes.data!.url_exportar, 'Exportar chamados'))} />
          <Botao titulo="Histórico" variante="fantasma" icone="time-outline" larguraTotal={false} onPress={() => (aoFechar(), void abrirNoPortal(opcoes.data!.url_historico, 'Histórico de chamados'))} />
        </View>
      ) : null}
    </Folha>
  );
}
