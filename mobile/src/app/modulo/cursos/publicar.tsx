import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { dataCurta } from '@/components/modulos/cursos/pecas';
import { Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Botao, BotaoIcone, Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useCursosGestao } from '@/hooks/modulos/cursos';
import { useCores } from '@/providers/tema';
import type { CursoGestao } from '@/services/modulos/cursos';
import { abrirNoPortal } from '@/utils/links';

type Filtro = 'todos' | 'abertos' | 'rascunhos' | 'encerrados';

const FILTROS: { valor: Filtro; rotulo: string }[] = [
  { valor: 'abertos', rotulo: 'Em aberto' },
  { valor: 'rascunhos', rotulo: 'Rascunhos' },
  { valor: 'encerrados', rotulo: 'Encerrados' },
  { valor: 'todos', rotulo: 'Todos' },
];

const ir = (pathname: string, params?: Record<string, string>) => router.push((params ? { pathname, params } : pathname) as unknown as Href);

/** Cursos para gerir (publicar, editar, capacitação inicial). A configuração do módulo é do SUPERADMIN e abre o portal. */
export default function CursosParaGerir() {
  const { data, isPending, error, refetch, isRefetching } = useCursosGestao();
  const [filtro, setFiltro] = useState<Filtro>('abertos');
  const cores = useCores();

  const passa = (c: CursoGestao) =>
    filtro === 'todos' || (filtro === 'rascunhos' ? !c.publicado : filtro === 'encerrados' ? c.publicado && c.vencido : c.publicado && !c.vencido);
  const lista = (data?.cursos ?? []).filter(passa);

  return (
    <TelaModulo
      titulo="Cursos"
      subtitulo="Publicar, editar e capacitação inicial"
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="add" rotulo="Novo curso" onPress={() => ir('/modulo/cursos/curso')} />}>
      {data ? (
        <>
          {data.superadmin ? (
            <Botao
              titulo="Configuração do módulo"
              icone="settings-outline"
              variante="secundario"
              onPress={() => void abrirNoPortal('/cursos/configuracao/', 'Configuração dos cursos')}
            />
          ) : null}
          <Pilulas opcoes={FILTROS} valor={filtro} aoMudar={setFiltro} />
          {lista.length === 0 ? (
            <EstadoVazio icone="school-outline" titulo="Nenhum curso aqui" texto="Toque em + para publicar um curso." />
          ) : (
            lista.map((c, i) => (
              <Entrada key={c.id} indice={i}>
                <Cartao onPress={() => ir('/modulo/cursos/curso', { id: String(c.id) })} acessibilidade={`Editar ${c.titulo}`} style={{ padding: 16, gap: 8 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="rotulo" tom="fraco" className="flex-1" numberOfLines={1}>
                      {c.tipo_nome}
                    </Texto>
                    <Selo
                      texto={!c.publicado ? 'Rascunho' : c.vencido ? 'Encerrado' : 'Publicado'}
                      cor={!c.publicado ? cores.texto3 : c.vencido ? estado.alerta : estado.sucesso}
                    />
                  </View>
                  <Texto variante="corpoForte">{c.titulo}</Texto>
                  <Texto variante="legenda" tom="suave">
                    {`Prazo ${dataCurta(c.prazo ?? '')}`}
                  </Texto>
                  <View className="flex-row flex-wrap gap-2">
                    {c.tipo === 'CAPACITACAO' ? (
                      <Botao titulo="Quem precisa fazer" icone="people-outline" tamanho="sm" variante="secundario" onPress={() => ir('/modulo/cursos/capacitacao', { id: String(c.id) })} />
                    ) : null}
                    {c.publicado ? (
                      <Botao titulo="Quadro" icone="grid-outline" tamanho="sm" variante="fantasma" onPress={() => ir('/modulo/cursos/gestao')} />
                    ) : null}
                    {c.publicado && c.vencido ? (
                      <Botao titulo="Analítico" icone="stats-chart-outline" tamanho="sm" variante="fantasma" onPress={() => ir('/modulo/cursos/analitico', { id: String(c.id) })} />
                    ) : null}
                  </View>
                </Cartao>
              </Entrada>
            ))
          )}
          <Texto variante="legenda" tom="fraco" style={{ color: marca[500] }}>
            {data.trava_portal ? 'O bloqueio do portal por curso vencido está ligado.' : 'O bloqueio do portal por curso vencido está desligado.'}
          </Texto>
        </>
      ) : null}
    </TelaModulo>
  );
}
