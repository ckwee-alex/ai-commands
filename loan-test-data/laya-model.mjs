export const modelRevision = 'd42786bdff8a7550316339c5fbf8f46caa83ea1b';

let modelPromise;

export function loadModel() {
  modelPromise ??= import('@receptron/laya')
    .then(({ Laya }) => Laya.load({ revision: modelRevision }))
    .catch((error) => {
      modelPromise = undefined;
      throw error;
    });
  return modelPromise;
}
