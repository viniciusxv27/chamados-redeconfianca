/**
 * Assiduidade da rede (/ponto/assiduidade/ do portal, tangerino/assiduidade.py): absenteísmo,
 * faltas, esquecimentos, % de marcação correta e ajustes — mês a mês, por loja e por pessoa.
 */
import { useState } from 'react';
import { View } from 'react-native';

import { SeletorTexto } from '@/components/modulos/ponto/gestao';
import { TelaModulo } from '@/components/modulos/comum';
import { NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { Cartao, Entrada, EstadoVazio, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAssiduidade } from '@/hooks/modulos/ponto';
import type { Metricas } from '@/services/modulos/ponto';

const COR_FAIXA: Record<Metricas['faixa_classe'], string> = {
  excelente: estado.sucesso,
  boa: '#14B8A6',
  regular: estado.alerta,
  atencao: estado.perigo,
  sem: '#6B7280',
};

function pct(v: number | null | undefined, casas = 1) {
  return v == null ? '—' : `${v.toFixed(casas).replace('.', ',')}%`;
}

type Aba = 'lojas' | 'pessoas' | 'destaques';

export default function Assiduidade() {
  const [meses, setMeses] = useState('3');
  const [setor, setSetor] = useState('');
  const [aba, setAba] = useState<Aba>('lojas');
  const { data, isPending, isError, error, refetch, isRefetching } = useAssiduidade(Number(meses), setor ? Number(setor) : null);

  return (
    <TelaModulo titulo="Assiduidade" subtitulo={data ? `Referência: ${data.ref_rotulo}` : 'Marcação correta e absenteísmo'} carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      <Segmentado
        opcoes={['2', '3', '4', '6'].map((m) => ({ valor: m, rotulo: `${m} meses` }))}
        valor={meses}
        aoMudar={setMeses}
      />
      {data ? (
        <>
          {data.setores.length > 1 ? <SeletorTexto rotulo="Loja" opcoes={data.setores.map((s) => ({ valor: String(s.id), nome: s.nome }))} valor={setor} aoEscolher={setSetor} todos="Rede inteira" /> : null}
          <Cartao style={{ padding: 16, gap: 10 }}>
            <Texto variante="rotulo" tom="suave">
              {data.setores.length > 1 ? 'Rede' : 'Loja'} mês a mês
            </Texto>
            {data.rede.map((m) => (
              <View key={m.rotulo} className="flex-row items-center gap-2">
                <Texto variante="corpoForte" style={{ width: 64 }}>
                  {m.rotulo}
                </Texto>
                <View className="flex-1">
                  <Texto variante="legenda" tom="suave">
                    Absenteísmo {pct(m.absenteismo, 2)} · marcação correta {pct(m.marcacao_correta)}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">
                    {m.faltas} falta(s) · {m.esquecimentos} esquecimento(s) · {m.ajustes} ajuste(s)
                  </Texto>
                </View>
                <Selo texto={m.faixa} cor={COR_FAIXA[m.faixa_classe] ?? '#6B7280'} />
              </View>
            ))}
            <Texto variante="legenda" tom="fraco">
              Faixas: {data.faixas.map((f) => `${f.rotulo} ${f.limite}`).join(' · ')}
            </Texto>
          </Cartao>
          <Segmentado
            opcoes={[
              { valor: 'lojas', rotulo: 'Lojas' },
              { valor: 'pessoas', rotulo: 'Pessoas' },
              { valor: 'destaques', rotulo: 'Destaques' },
            ]}
            valor={aba}
            aoMudar={setAba}
          />
          {aba === 'lojas'
            ? data.lojas.map((l, i) => {
                const m = l.meses[data.ref];
                return (
                  <Entrada key={`${l.id ?? 'sem'}`} indice={i < 8 ? i : 0}>
                    <Cartao style={{ padding: 14, gap: 4 }}>
                      <View className="flex-row items-center gap-2">
                        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                          {l.nome}
                        </Texto>
                        {m ? <Selo texto={m.faixa} cor={COR_FAIXA[m.faixa_classe] ?? '#6B7280'} /> : null}
                      </View>
                      <Texto variante="legenda" tom="suave">
                        {l.pessoas} pessoa(s) · absenteísmo {pct(m?.absenteismo, 2)} · correta {pct(m?.marcacao_correta)}
                      </Texto>
                      {l.evolucao_correta != null ? (
                        <Texto variante="legenda" style={{ color: l.evolucao_correta < 0 ? estado.perigo : estado.sucesso }}>
                          Marcação correta {l.evolucao_correta >= 0 ? '+' : ''}
                          {pct(l.evolucao_correta)} sobre o mês anterior
                        </Texto>
                      ) : null}
                    </Cartao>
                  </Entrada>
                );
              })
            : null}
          {aba === 'pessoas'
            ? data.pessoas.slice(0, 300).map((p) => (
                <Cartao key={p.id} style={{ padding: 12, gap: 2 }}>
                  <View className="flex-row items-center gap-2">
                    <NomeColaborador id={p.id} nome={p.nome} variante="corpoForte" className="flex-1" numberOfLines={1} />
                    {p.ref ? <Selo texto={p.ref.faixa} cor={COR_FAIXA[p.ref.faixa_classe] ?? '#6B7280'} /> : null}
                  </View>
                  <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                    {p.loja}
                    {p.ref ? ` · ${p.ref.faltas} falta(s) · ${p.ref.esquecimentos} esquec. · correta ${pct(p.ref.marcacao_correta)}` : ' · sem dados no mês'}
                  </Texto>
                </Cartao>
              ))
            : null}
          {aba === 'destaques' ? (
            data.destaques.length ? (
              <Cartao style={{ padding: 16, gap: 6 }}>
                <Texto variante="legenda" tom="suave">
                  Regularidade exemplar em {data.ref_rotulo}: veio, bateu tudo certo e não pediu ajuste.
                </Texto>
                {data.destaques.map((p) => (
                  <NomeColaborador key={p.id} id={p.id} nome={`${p.nome} · ${p.loja}`} variante="corpo" />
                ))}
              </Cartao>
            ) : (
              <EstadoVazio icone="ribbon-outline" titulo="Sem destaques no mês" />
            )
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
