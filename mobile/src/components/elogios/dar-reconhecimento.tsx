/**
 * "Dar reconhecimento" — o /compliments/create/ da web: uma pessoa ou um setor, de 1 a 5 estrelas e
 * o comentário (tudo obrigatório; ninguém reconhece a si mesmo — a regra é a da view do portal).
 */
import { useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { AvisoErro, Folha } from '@/components/chamados/folha';
import { Avatar, Campo, Icone, Pressionavel, Segmentado, Texto } from '@/components/ui';
import { marca, raios } from '@/constants/theme';
import { useDarReconhecimento, useDestinosReconhecimento } from '@/hooks/consultas';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { comAlfa } from '@/utils/formatar';

type Alvo = { tipo: 'pessoa' | 'setor'; id: number; nome: string; foto?: string | null; detalhe?: string | null };

export function DarReconhecimento({ aberta, aoFechar, aoEnviar }: { aberta: boolean; aoFechar: () => void; aoEnviar?: (mensagem: string) => void }) {
  const cores = useCores();
  const dar = useDarReconhecimento();
  const [tipo, setTipo] = useState<'pessoa' | 'setor'>('pessoa');
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');
  const [alvo, setAlvo] = useState<Alvo | null>(null);
  const [estrelas, setEstrelas] = useState(5);
  const [comentario, setComentario] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 300);
    return () => clearTimeout(t);
  }, [texto]);
  const destinos = useDestinosReconhecimento(busca, aberta && !alvo && busca.length >= 2);
  const lista: Alvo[] =
    tipo === 'pessoa'
      ? (destinos.data?.pessoas ?? []).map((p) => ({ tipo: 'pessoa', id: p.id, nome: p.nome, foto: p.foto, detalhe: p.setor }))
      : (destinos.data?.setores ?? []).map((s) => ({ tipo: 'setor', id: s.id, nome: s.nome }));

  function limpar() {
    setAlvo(null);
    setTexto('');
    setComentario('');
    setEstrelas(5);
    dar.reset();
  }

  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Dar reconhecimento"
      subtitulo="Reconheça quem fez a diferença. Aparece no mural da rede."
      acao={{
        titulo: 'Enviar reconhecimento',
        icone: 'heart',
        carregando: dar.isPending,
        desativado: !alvo || !comentario.trim(),
        onPress: () =>
          alvo &&
          dar.mutate(
            { tipo: alvo.tipo, alvo: alvo.id, estrelas, comentario: comentario.trim() },
            {
              onSuccess: (r) => {
                limpar();
                aoEnviar?.(r.mensagem);
                aoFechar();
              },
            },
          ),
      }}>
      <Segmentado
        opcoes={[
          { valor: 'pessoa', rotulo: 'Uma pessoa' },
          { valor: 'setor', rotulo: 'Um setor' },
        ]}
        valor={tipo}
        aoMudar={(t) => {
          setTipo(t);
          setAlvo(null);
        }}
      />
      {alvo ? (
        <View className="flex-row items-center gap-3 rounded-md px-3 py-3" style={{ backgroundColor: comAlfa(marca[500], 0.1) }}>
          {alvo.tipo === 'pessoa' ? <Avatar nome={alvo.nome} foto={alvo.foto} tamanho={36} /> : <Icone nome="business" tamanho={26} cor={marca[500]} />}
          <View className="flex-1">
            <Texto variante="corpoForte">{alvo.nome}</Texto>
            {alvo.detalhe ? (
              <Texto variante="legenda" tom="fraco">
                {alvo.detalhe}
              </Texto>
            ) : null}
          </View>
          <Pressionavel onPress={() => setAlvo(null)} hitSlop={8} accessibilityLabel="Trocar">
            <Texto variante="legenda" tom="marca">
              Trocar
            </Texto>
          </Pressionavel>
        </View>
      ) : (
        <View style={{ gap: 6 }}>
          <Campo icone="search" placeholder={tipo === 'pessoa' ? 'Buscar pelo nome' : 'Buscar o setor'} value={texto} onChangeText={setTexto} autoCorrect={false} />
          {busca.length >= 2 ? (
            destinos.isFetching && !destinos.data ? (
              <ActivityIndicator color={marca[500]} />
            ) : (
              lista.slice(0, 15).map((a) => (
                <Pressionavel key={`${a.tipo}-${a.id}`} onPress={() => setAlvo(a)} vibrar escala={0.98} style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10, paddingHorizontal: 6, borderRadius: raios.md }}>
                  {a.tipo === 'pessoa' ? <Avatar nome={a.nome} foto={a.foto} tamanho={32} /> : <Icone nome="business-outline" tamanho={22} cor={cores.texto2} />}
                  <View className="flex-1">
                    <Texto variante="corpoForte" numberOfLines={1}>
                      {a.nome}
                    </Texto>
                    {a.detalhe ? (
                      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                        {a.detalhe}
                      </Texto>
                    ) : null}
                  </View>
                </Pressionavel>
              ))
            )
          ) : (
            <Texto variante="legenda" tom="fraco">
              Digite ao menos 2 letras.
            </Texto>
          )}
        </View>
      )}
      <View style={{ gap: 8 }}>
        <Texto variante="legenda" tom="suave">
          Avaliação
        </Texto>
        <View className="flex-row gap-2">
          {[1, 2, 3, 4, 5].map((n) => (
            <Pressionavel key={n} onPress={() => setEstrelas(n)} hitSlop={6} escala={0.85} accessibilityLabel={`${n} estrela${n > 1 ? 's' : ''}`}>
              <Icone nome={n <= estrelas ? 'star' : 'star-outline'} tamanho={32} cor="#F59E0B" />
            </Pressionavel>
          ))}
        </View>
      </View>
      <Campo rotulo="Comentário" placeholder="Conte o que a pessoa (ou o setor) fez" value={comentario} onChangeText={setComentario} multiline />
      <AvisoErro mensagem={dar.isError ? mensagemDoErro(dar.error) : null} />
    </Folha>
  );
}
