// Names shown for each kind of sealed product (the server sends the code on the left)
export const KINDS = {
  booster_box: 'Booster box', booster_box_case: 'Booster box case', half_booster_box: 'Half booster box',
  elite_trainer_box: 'Elite Trainer Box', booster_bundle: 'Booster bundle', booster_bundle_case: 'Bundle case',
  booster_pack: 'Booster pack', blister: 'Blister', tin: 'Tin', collection_box: 'Collection box',
  build_battle: 'Build & Battle', deck: 'Deck', binder_accessory: 'Accessory', other: 'Other',
}
export const kindLabel = k => KINDS[k] || 'Sealed product'

