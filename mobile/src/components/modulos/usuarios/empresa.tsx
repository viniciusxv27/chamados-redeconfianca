/**
 * "Empresa de contratação" (09/12/2026): texto livre com as sugestões que o portal já conhece
 * (users/empresas_contratacao.py — as já digitadas, os emitentes de NF-e…), em chips tocáveis.
 */
import { ScrollView } from 'react-native';

import { Campo, Chip } from '@/components/ui';

function chave(t: string) {
  return t
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase();
}

export function CampoEmpresa({ valor, aoMudar, sugestoes, editavel = true }: { valor: string; aoMudar: (v: string) => void; sugestoes: string[]; editavel?: boolean }) {
  const busca = chave(valor.trim());
  const lista = sugestoes.filter((s) => chave(s) !== busca && (!busca || chave(s).includes(busca))).slice(0, 8);
  return (
    <>
      <Campo rotulo="Empresa de contratação" placeholder="Razão social da empresa do vínculo" value={valor} onChangeText={aoMudar} maxLength={150} autoCapitalize="characters" editable={editavel} />
      {editavel && lista.length ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} keyboardShouldPersistTaps="handled" contentContainerStyle={{ gap: 8 }}>
          {lista.map((s) => (
            <Chip key={s} rotulo={s} ativo={false} onPress={() => aoMudar(s)} />
          ))}
        </ScrollView>
      ) : null}
    </>
  );
}
